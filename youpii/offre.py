"""Formule de chaque site (offre.json) : gratuit la première période, puis payant.

Un site gratuit déjà en ligne ne se modifie plus avec le chat, seulement dans
l'administration WordPress. Les sites payants restent modifiables avec Youpi.
"""

from __future__ import annotations

import datetime
import json

from . import config, parcours

GRATUIT, PAYANT, SUPPRIME = "gratuit", "payant", "supprime"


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
    """Passe un site en payant (paiement reçu) ou le remet en gratuit.
    fin par défaut : dans YOUPII_PRO_MOIS mois, à partir de la fin en cours si elle est plus tard
    (renouvellement anticipé)."""
    if formule not in (GRATUIT, PAYANT):
        raise ValueError(f"formule inconnue : {formule}")
    if fin:
        datetime.date.fromisoformat(fin)  # contrôle du format AAAA-MM-JJ
    data = read(site_id)
    before = data.get("formule")
    data["formule"] = formule
    if formule == PAYANT:
        start = datetime.date.today()
        # Renouvellement anticipé d'une offre payante seulement : la période gratuite restante
        # ne s'ajoute pas à l'année payée.
        if before == PAYANT and data.get("fin") and data["fin"] > start.isoformat():
            start = datetime.date.fromisoformat(data["fin"])
        data["fin"] = fin or _plus_months(start, config.PRO_MOIS).isoformat()
        data["rappels"] = []
        data["paye_le"] = datetime.date.today().isoformat()
    elif fin:
        data["fin"] = fin
    _write(site_id, data)
    return data


def update(site_id: str, **changes) -> dict:
    data = read(site_id)
    data.update(changes)
    _write(site_id, data)
    return data


def all_sites() -> list[str]:
    from pathlib import Path

    root = Path(config.VERSIONS_DIR)
    return sorted(p.parent.name for p in root.glob("*/offre.json")) if root.is_dir() else []


def is_online(site_id: str) -> bool:
    try:
        state = json.loads((parcours.store(site_id).dir / "en_ligne.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return "wordpress" in state.get("etapes", [])


def chat_editable(site_id: str) -> bool:
    """Modifiable avec Youpi : pas encore en ligne, ou formule payante en cours."""
    if not is_online(site_id):
        return True
    data = read(site_id)
    if data.get("formule") != PAYANT or data.get("suspendu_le"):
        return False
    fin = data.get("fin")
    if not fin:
        return True
    return datetime.date.fromisoformat(fin) >= datetime.date.today() - datetime.timedelta(days=config.PRO_GRACE_JOURS)
