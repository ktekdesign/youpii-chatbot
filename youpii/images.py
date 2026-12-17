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
from pathlib import Path

import httpx

from .plan import SitePlan, iter_images

PIXABAY_URL = "https://pixabay.com/api/"
PEXELS_URL = "https://api.pexels.com/v1/search"


def _pixabay(query: str, key: str, http: httpx.Client) -> tuple[str, str, str] | None:
    r = http.get(
        PIXABAY_URL,
        params={
            "key": key,
            "q": query[:100],
            "image_type": "photo",
            "orientation": "horizontal",
            "safesearch": "true",
            "per_page": 3,
        },
    )
    r.raise_for_status()
    hits = r.json().get("hits", [])
    if not hits:
        return None
    hit = hits[0]
    return hit["largeImageURL"], f"pixabay-{hit['id']}", f"{hit.get('user', '')} / Pixabay"


def _pexels(query: str, key: str, http: httpx.Client) -> tuple[str, str, str] | None:
    r = http.get(
        PEXELS_URL,
        params={"query": query, "per_page": 1, "orientation": "landscape"},
        headers={"Authorization": key},
    )
    r.raise_for_status()
    photos = r.json().get("photos", [])
    if not photos:
        return None
    photo = photos[0]
    return photo["src"]["large"], f"pexels-{photo['id']}", f"{photo.get('photographer', '')} / Pexels"


def provider_name() -> str | None:
    if os.environ.get("PIXABAY_API_KEY"):
        return "Pixabay"
    if os.environ.get("PEXELS_API_KEY"):
        return "Pexels"
    return None


def fill_stock_images(plan: SitePlan, media_dir: str | Path, http: httpx.Client | None = None) -> int:
    """Cherche et télécharge une photo pour chaque image vide. Renvoie le nombre trouvé."""
    http = http or httpx.Client(timeout=30, follow_redirects=True)
    pixabay_key = os.environ.get("PIXABAY_API_KEY")
    pexels_key = os.environ.get("PEXELS_API_KEY")
    if pixabay_key:
        search = lambda q: _pixabay(q, pixabay_key, http)  # noqa: E731
    elif pexels_key:
        search = lambda q: _pexels(q, pexels_key, http)  # noqa: E731
    else:
        return 0

    media_dir = Path(media_dir)
    media_dir.mkdir(parents=True, exist_ok=True)
    found = 0
    cache: dict[str, tuple[str, str]] = {}
    for img in iter_images(plan):
        if img.url or not img.recherche:
            continue
        if img.recherche not in cache:
            result = search(img.recherche)
            if result is None:
                cache[img.recherche] = ("", "")
            else:
                url, name, credit = result
                ext = re.search(r"\.(jpe?g|png|webp)", url.lower())
                path = media_dir / f"{name}.{ext.group(1) if ext else 'jpg'}"
                if not path.exists():
                    r = http.get(url)
                    r.raise_for_status()
                    path.write_bytes(r.content)
                cache[img.recherche] = (str(path.resolve()), credit)
        img.url, img.credit = cache[img.recherche]
        found += bool(img.url)
    return found
