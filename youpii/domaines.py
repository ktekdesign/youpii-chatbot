"""Nom de domaine de l'offre Pro : format, disponibilité, suggestions.

La disponibilité est indicative : RDAP (registre officiel du domaine), sinon DNS (un domaine
sans serveurs de noms n'est en général pas enregistré). L'achat final la confirme.
"""

from __future__ import annotations

import logging
import re
import threading
import time

import httpx

from . import config

log = logging.getLogger(__name__)

LIBRE, PRIS, INCONNU = "libre", "pris", "inconnu"
# Sans RDAP (ex. .bj), un domaine absent du DNS est seulement « probablement libre » : il peut être
# enregistré sans être délégué. L'équipe confirme avant l'achat.
PROBABLE = "probable"
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_bootstrap: dict = {"t": 0.0, "services": {}}
_lock = threading.Lock()


def clean(text: str) -> str | None:
    """« https://www.MonSite.com/ » -> « monsite.com ». None si ce n'est pas un nom de domaine valable."""
    value = (text or "").strip().lower()
    value = re.sub(r"^[a-z]+://", "", value).split("/")[0].split("?")[0].rstrip(".")
    if value.startswith("www."):
        value = value[4:]
    labels = value.split(".")
    if len(value) > 253 or len(labels) < 2 or not all(_LABEL.match(x) for x in labels):
        return None
    if labels[-1].isdigit() or len(labels[-1]) < 2:
        return None
    return value


def name_part(text: str) -> str:
    """Partie « nom » d'une demande (« Mon Atelier », « monatelier.com ») -> « monatelier »."""
    value = (clean(text) or text or "").lower().split(".")[0]
    value = re.sub(r"[^a-z0-9-]+", "", value.replace(" ", "")).strip("-")
    return value[:63]


def _services(client: httpx.Client) -> dict:
    with _lock:
        if _bootstrap["services"] and time.time() - _bootstrap["t"] < 86400:
            return _bootstrap["services"]
    services = {}
    try:
        data = client.get(config.RDAP_BOOTSTRAP, timeout=15).json()
        for tlds, urls in data.get("services", []):
            for tld in tlds:
                if urls:
                    services[tld.lower()] = urls[0].rstrip("/") + "/"
    except (httpx.HTTPError, ValueError) as err:
        log.warning("annuaire RDAP indisponible : %s", err)
    with _lock:
        if services:
            _bootstrap.update(t=time.time(), services=services)
        return _bootstrap["services"]


def _rdap(domain: str, client: httpx.Client) -> str:
    tld = domain.rsplit(".", 1)[-1]
    base = _services(client).get(tld)
    if not base:
        return INCONNU
    try:
        r = client.get(base + "domain/" + domain, timeout=15, headers={"Accept": "application/rdap+json"})
    except httpx.HTTPError:
        return INCONNU
    if r.status_code == 404:
        return LIBRE
    if r.status_code == 200:
        return PRIS
    return INCONNU


def _dns(domain: str, client: httpx.Client) -> str:
    try:
        r = client.get(config.DOH_URL, params={"name": domain, "type": "NS"}, timeout=10,
                       headers={"Accept": "application/dns-json"})
        data = r.json()
    except (httpx.HTTPError, ValueError):
        return INCONNU
    if data.get("Status") == 3:  # NXDOMAIN : aucun enregistrement
        return PROBABLE
    if data.get("Status") == 0 and (data.get("Answer") or data.get("Authority")):
        return PRIS
    return INCONNU


def disponible(domain: str, client: httpx.Client | None = None) -> str:
    """LIBRE (registre officiel), PROBABLE (absent du DNS), PRIS ou INCONNU."""
    client = client or httpx.Client(follow_redirects=True)
    result = _rdap(domain, client)
    if result == INCONNU:
        result = _dns(domain, client)
    return result


def suggestions(domain: str, allowed, client: httpx.Client | None = None, limit: int = 3) -> list[str]:
    """Autres domaines libres : même nom avec d'autres extensions, puis variantes simples."""
    name = domain.split(".")[0]
    ext = domain.split(".", 1)[1]
    candidates = [f"{name}.{e}" for e in config.DOMAINE_EXTENSIONS_SUGGEREES if e != ext]
    candidates += [f"{name}{suffix}.{ext}" for suffix in ("-bj", "-africa", "-online")]
    found, checks = [], 0
    for candidate in candidates:
        if len(found) >= limit or checks >= 6:  # nombre de requêtes borné
            break
        if allowed(candidate) and clean(candidate):
            checks += 1
            if disponible(candidate, client) in (LIBRE, PROBABLE):
                found.append(candidate)
    return found
