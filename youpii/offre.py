"""Formule de chaque site (offre.json) : gratuit la première période, puis payant.

Un site gratuit déjà en ligne ne se modifie plus avec le chat, seulement dans
l'administration WordPress. Les sites payants restent modifiables avec Youpii.
"""

from __future__ import annotations

import datetime
import json

from . import config, parcours

GRATUIT, PAYANT = "gratuit", "payant"


def _path(site_id: str):
    return parcours.store(site_id).dir / "offre.json"


def read(site_id: str) -> dict:
    try:
        return json.loads(_path(site_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(site_id: str, data: dict) -> None:
    _path(site_id).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _plus_months(start: datetime.date, months: int) -> datetime.date:
    m = start.month - 1 + months
    return start.replace(year=start.year + m // 12, month=m % 12 + 1, day=min(start.day, 28))


def record_free(site_id: str) -> str:
    """Note la période gratuite à la première mise en ligne. Renvoie la date de fin."""
    data = read(site_id)
    if data.get("fin"):
        return data["fin"]
    start = datetime.date.today()
    end = _plus_months(start, config.MOIS_GRATUITS)
    _write(site_id, {"formule": GRATUIT, "debut": start.isoformat(), "fin": end.isoformat()})
    return end.isoformat()


def set_formule(site_id: str, formule: str, fin: str = "") -> dict:
    """Passe un site en payant (paiement reçu) ou le remet en gratuit. fin par défaut : dans 1 an."""
    if formule not in (GRATUIT, PAYANT):
        raise ValueError(f"formule inconnue : {formule}")
    if fin:
        datetime.date.fromisoformat(fin)  # contrôle du format AAAA-MM-JJ
    data = read(site_id)
    data["formule"] = formule
    if formule == PAYANT:
        data["fin"] = fin or _plus_months(datetime.date.today(), 12).isoformat()
        data["paye_le"] = datetime.date.today().isoformat()
    elif fin:
        data["fin"] = fin
    _write(site_id, data)
    return data


def is_online(site_id: str) -> bool:
    try:
        state = json.loads((parcours.store(site_id).dir / "en_ligne.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return "wordpress" in state.get("etapes", [])


def chat_editable(site_id: str) -> bool:
    """Modifiable avec Youpii : pas encore en ligne, ou formule payante."""
    return not is_online(site_id) or read(site_id).get("formule") == PAYANT
