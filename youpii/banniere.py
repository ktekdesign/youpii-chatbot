"""Bannière « Site créé gratuitement avec Youpi » des sites gratuits, posée par Cloudflare.

Un Worker (youpii/cloudflare/banniere.js) tourne sur *.<YOUPII_DOMAINE> et ajoute la bannière
aux pages HTML. Il ne tourne pas sur les fichiers (wp-content, wp-includes), l'API et l'admin.
Hôtes sans bannière : adresses réservées (chat, webmail...) et sites Pro encore sur un
sous-domaine. `youpii banniere` l'installe ; le passage en Pro met la liste à jour.
Coût : le plan gratuit de Workers compte 100 000 requêtes par jour pour tout le compte.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import config, offre, parcours

SCRIPT = Path(__file__).resolve().parent / "cloudflare" / "banniere.js"
MODULE = "banniere.js"
# Chemins sans Worker : fichiers, API et admin (moins de requêtes facturées, rien à modifier).
SANS_WORKER = ("wp-content", "wp-includes", "wp-json", "wp-admin")


def excluded_hosts(domain: str) -> list[str]:
    from .web.app import RESERVED_ADDRESSES

    hosts = {domain} | {f"{name}.{domain}" for name in RESERVED_ADDRESSES}
    for site_id in offre.all_sites():
        data = offre.read(site_id)
        if data.get("formule") != offre.PAYANT:
            continue
        for name in (data.get("ancien_domaine"), _online_domain(site_id)):
            if name and name.endswith("." + domain):
                hosts.add(name)
    return sorted(hosts)


def _online_domain(site_id: str) -> str:
    try:
        return json.loads((parcours.store(site_id).dir / "en_ligne.json").read_text(encoding="utf-8")).get("domain", "")
    except (OSError, ValueError):
        return ""


def routes(domain: str) -> dict[str, str | None]:
    r: dict[str, str | None] = {f"*.{domain}/*": config.BANNIERE_WORKER}
    r.update({f"*.{domain}/{p}/*": None for p in SANS_WORKER})
    return r


def install(cf, domain: str) -> list[str]:
    """Crée ou met à jour le Worker et ses routes. Renvoie les hôtes exclus."""
    hosts = excluded_hosts(domain)
    url = config.BANNIERE_URL or f"https://chat.{domain}"
    cf.upload_worker(config.BANNIERE_WORKER, MODULE, SCRIPT.read_text(encoding="utf-8"), [
        {"type": "plain_text", "name": "YOUPI_URL", "text": url},
        {"type": "plain_text", "name": "EXCLUS", "text": ",".join(hosts)},
        {"type": "plain_text", "name": "JOURS", "text": str(config.BANNIERE_JOURS)},
    ])
    cf.ensure_worker_routes(routes(domain))
    return hosts


def remove(cf, domain: str) -> None:
    cf.delete_worker_routes(list(routes(domain)))
    cf.delete_worker(config.BANNIERE_WORKER)


def refresh(cf, domain: str) -> bool:
    """Met à jour la liste des hôtes exclus si la bannière est installée (passage en Pro)."""
    pattern = f"*.{domain}/*"
    installed = any(r["pattern"] == pattern and r.get("script") == config.BANNIERE_WORKER
                    for r in cf.worker_routes())
    if installed:
        install(cf, domain)
    return installed
