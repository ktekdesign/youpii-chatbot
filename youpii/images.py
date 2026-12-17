"""Complète les images sans URL à partir d'une banque d'images gratuite.

Sources, dans l'ordre de préférence :
- Pixabay (PIXABAY_API_KEY) : clé gratuite visible sur pixabay.com/api/docs une fois connecté.
- Pexels (PEXELS_API_KEY) : gardé pour les clés existantes (Pexels n'en délivre plus).

Les photos sont téléchargées dans le dossier du site (Pixabay interdit d'afficher
ses URL directement), puis envoyées dans la médiathèque WordPress à la publication.
Sans clé, les images restent vides et le rendu les ignore.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx

from .plan import Image, SitePlan

PIXABAY_URL = "https://pixabay.com/api/"
PEXELS_URL = "https://api.pexels.com/v1/search"


@dataclass
class Candidate:
    id: str  # ex. « pixabay-123 »
    preview: str  # petite version (environ 640 px), pour le choix
    large: str  # version téléchargée pour le site
    credit: str


def _pixabay(query: str, key: str, http: httpx.Client, count: int) -> list[Candidate]:
    r = http.get(
        PIXABAY_URL,
        params={
            "key": key,
            "q": query[:100],
            "image_type": "photo",
            "orientation": "horizontal",
            "safesearch": "true",
            "per_page": max(3, count),
        },
    )
    r.raise_for_status()
    return [
        Candidate(f"pixabay-{h['id']}", h.get("webformatURL") or h["largeImageURL"], h["largeImageURL"],
                  f"{h.get('user', '')} / Pixabay")
        for h in r.json().get("hits", [])[:count]
    ]


def _pexels(query: str, key: str, http: httpx.Client, count: int) -> list[Candidate]:
    r = http.get(
        PEXELS_URL,
        params={"query": query, "per_page": count, "orientation": "landscape"},
        headers={"Authorization": key},
    )
    r.raise_for_status()
    return [
        Candidate(f"pexels-{p['id']}", p["src"].get("medium") or p["src"]["large"], p["src"]["large"],
                  f"{p.get('photographer', '')} / Pexels")
        for p in r.json().get("photos", [])[:count]
    ]


def provider_name() -> str | None:
    if os.environ.get("PIXABAY_API_KEY"):
        return "Pixabay"
    if os.environ.get("PEXELS_API_KEY"):
        return "Pexels"
    return None


SECTION_NAMES = {
    "accroche": "bannière d'accueil", "a_propos": "présentation", "services": "services", "equipe": "équipe",
    "galerie": "galerie de réalisations", "temoignages": "témoignages", "actualites": "actualités",
    "appel_action": "appel à l'action", "don": "appel aux dons", "contact": "contact",
}


def images_with_context(plan: SitePlan):
    """(image, description de l'endroit où elle sera publiée) pour chaque image du plan."""
    for page in plan.pages:
        for section in page.sections:
            where = f"page « {page.titre} », section {SECTION_NAMES.get(section.type, section.type)}"
            titre = getattr(section, "titre", "")
            if titre:
                where += f" « {titre} »"
            for value in section.__dict__.values():
                if isinstance(value, Image):
                    yield value, where
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, Image):
                            yield item, where
                        elif isinstance(getattr(item, "image", None), Image):
                            label = getattr(item, "nom", "") or getattr(item, "titre", "")
                            yield item.image, where + (f", pour « {label} »" if label else "")


# Le choix d'une photo : (aperçus, description) -> (numéro choisi à partir de 1 ou 0, nouvelle recherche)
Chooser = Callable[[list[bytes], str], tuple[int, str]]


def fill_stock_images(plan: SitePlan, media_dir: str | Path, http: httpx.Client | None = None,
                      choose: Chooser | None = None, context: str = "") -> int:
    """Cherche et télécharge une photo pour chaque image vide. Renvoie le nombre trouvé.

    Avec `choose`, plusieurs photos sont proposées à l'IA, qui garde celle qui correspond
    à l'activité du client et à la section (ou demande une autre recherche, ou aucune)."""
    http = http or httpx.Client(timeout=30, follow_redirects=True)
    pixabay_key = os.environ.get("PIXABAY_API_KEY")
    pexels_key = os.environ.get("PEXELS_API_KEY")
    count = 8 if choose else 3
    if pixabay_key:
        search = lambda q: _pixabay(q, pixabay_key, http, count)  # noqa: E731
    elif pexels_key:
        search = lambda q: _pexels(q, pexels_key, http, count)  # noqa: E731
    else:
        return 0

    media_dir = Path(media_dir)
    media_dir.mkdir(parents=True, exist_ok=True)
    found = 0
    used: dict[str, tuple[str, str]] = {}  # identifiant -> (fichier, crédit)
    by_query: dict[str, Candidate] = {}
    for img, where in images_with_context(plan):
        if img.url or not img.recherche:
            continue
        description = f"Activité du client : {context or plan.nom}. Emplacement : {where}. Photo attendue : {img.alt}"
        chosen = _pick(img.recherche, search, choose, description, http, set(used))
        if chosen is None and img.recherche in by_query:
            chosen = by_query[img.recherche]  # mieux vaut la même photo pertinente que rien
        if chosen is None:
            continue
        by_query.setdefault(img.recherche, chosen)
        if chosen.id not in used:
            ext = re.search(r"\.(jpe?g|png|webp)", chosen.large.lower())
            path = media_dir / f"{chosen.id}.{ext.group(1) if ext else 'jpg'}"
            if not path.exists():
                r = http.get(chosen.large)
                r.raise_for_status()
                path.write_bytes(r.content)
            used[chosen.id] = (str(path.resolve()), chosen.credit)
        img.url, img.credit = used[chosen.id]
        found += 1
    return found


def _pick(query: str, search, choose: Chooser | None, description: str, http: httpx.Client,
          used: set[str]) -> Candidate | None:
    for _ in range(2):  # recherche demandée, puis au plus une recherche proposée par l'IA
        results = search(query)
        candidates = [c for c in results if c.id not in used]
        if choose is None:
            # Sans IA : une photo neuve si possible, sinon la même que plus haut plutôt que rien.
            return (candidates or results or [None])[0]
        if not candidates:
            return None
        previews = []
        for c in candidates:
            try:
                r = http.get(c.preview)
                r.raise_for_status()
                previews.append(r.content)
            except httpx.HTTPError:
                previews.append(b"")
        kept = [(c, p) for c, p in zip(candidates, previews) if p]
        if not kept:
            return candidates[0]
        number, new_query = choose([p for _, p in kept], description)
        if 1 <= number <= len(kept):
            return kept[number - 1][0]
        if not new_query or new_query == query:
            return None
        query = new_query
    return None
