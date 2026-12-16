"""Complète les images sans URL à l'aide de la banque d'images Pexels (gratuite).

Sans clé PEXELS_API_KEY, les images restent vides et le rendu les ignore :
le site reste correct, simplement sans photo à cet endroit.
"""

from __future__ import annotations

import os

import httpx

from .plan import Image, SitePlan

PEXELS_URL = "https://api.pexels.com/v1/search"


def _iter_images(plan: SitePlan):
    for page in plan.pages:
        for section in page.sections:
            for value in section.__dict__.values():
                if isinstance(value, Image):
                    yield value
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, Image):
                            yield item
                        elif hasattr(item, "image") and isinstance(item.image, Image):
                            yield item.image


def fill_stock_images(plan: SitePlan, api_key: str | None = None, http: httpx.Client | None = None) -> int:
    """Cherche une photo pour chaque image vide. Renvoie le nombre d'images trouvées."""
    api_key = api_key or os.environ.get("PEXELS_API_KEY")
    if not api_key:
        return 0
    http = http or httpx.Client(timeout=15)
    found = 0
    cache: dict[str, str] = {}
    for img in _iter_images(plan):
        if img.url or not img.recherche:
            continue
        if img.recherche not in cache:
            r = http.get(
                PEXELS_URL,
                params={"query": img.recherche, "per_page": 1, "orientation": "landscape"},
                headers={"Authorization": api_key},
            )
            r.raise_for_status()
            photos = r.json().get("photos", [])
            cache[img.recherche] = photos[0]["src"]["large"] if photos else ""
        img.url = cache[img.recherche]
        found += bool(img.url)
    return found
