"""Dépenses d'IA : coût réel de chaque appel, plafonds par conversation, par site et par jour.

Chaque appel à l'API passe par `record()` (via ai.usage_summary). Le coût est ajouté :
- à la conversation en cours (YOUPII_BUDGET_CONVERSATION_USD, 0,30 $ par défaut) ;
- au site en cours, sur 365 jours glissants (YOUPII_BUDGET_SITE_AN_USD, 10 $) ;
- au total du jour pour tout le service (YOUPII_BUDGET_JOUR_USD, 10 $), avec une alerte
  à 50 % et 80 % ; à 100 %, plus de nouvelle conversation ni de nouvel appel.

La conversation et le site en cours sont donnés par `portee()` autour du travail (un fil par
travail dans le chat). Un plafond atteint lève `BudgetDepasse` avant l'appel suivant.
"""

from __future__ import annotations

import contextvars
import datetime
import json
import logging
import os
import threading
from contextlib import contextmanager
from pathlib import Path

from . import config

log = logging.getLogger("youpii.budget")

# Prix en dollars par million de jetons : entrée, sortie (cache lu : 10 % de l'entrée,
# cache écrit : 125 %). Réglable par YOUPII_PRIX_MODELES (JSON), ex.
# {"claude-haiku-5-5": [0.10, 0.50], "claude-sonnet-5-5": [2, 10]}.
PRIX_DEFAUT = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
SEUILS_ALERTE = (0.5, 0.8, 1.0)


class BudgetDepasse(RuntimeError):
    """Plafond atteint ; `kind` : conversation, site ou jour."""

    def __init__(self, kind: str):
        super().__init__(f"budget {kind} atteint")
        self.kind = kind


class Compteur:
    """Dépense d'une conversation (gardée dans la session du chat)."""

    def __init__(self, total: float = 0.0):
        self.total = total


_conversation: contextvars.ContextVar[Compteur | None] = contextvars.ContextVar("conversation", default=None)
_site: contextvars.ContextVar[str] = contextvars.ContextVar("site", default="")
_lock = threading.Lock()


def prix() -> dict[str, tuple[float, float]]:
    table = dict(PRIX_DEFAUT)
    raw = os.environ.get("YOUPII_PRIX_MODELES", "").strip()
    if raw:
        try:
            table.update({k: (float(v[0]), float(v[1])) for k, v in json.loads(raw).items()})
        except (ValueError, TypeError, IndexError, AttributeError):
            log.error("YOUPII_PRIX_MODELES invalide : prix par défaut gardés")
    return table


def cout(model: str, usage) -> float:
    """Coût en dollars d'un appel, d'après son `usage`. Modèle inconnu : prix du plus cher."""
    table = prix()
    match = table.get(model) or next((v for k, v in table.items() if model and model.startswith(k)), None)
    entree, sortie = match or max(table.values())
    lu = getattr(usage, "cache_read_input_tokens", 0) or 0
    ecrit = getattr(usage, "cache_creation_input_tokens", 0) or 0
    return ((usage.input_tokens or 0) * entree + lu * entree * 0.1 + ecrit * entree * 1.25
            + (usage.output_tokens or 0) * sortie) / 1_000_000


def _path() -> Path:
    return Path(os.environ.get("YOUPII_BUDGET_FICHIER") or Path(config.VERSIONS_DIR).parent / "budget.json")


def _load() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _save(data: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _today() -> str:
    return datetime.date.today().isoformat()


def _site_entry(data: dict, site_id: str, today: datetime.date) -> dict:
    """Dépense d'un site sur 365 jours glissants (remise à zéro un an après le début)."""
    entry = data.setdefault("sites", {}).get(site_id)
    if not entry or datetime.date.fromisoformat(entry["debut"]) + datetime.timedelta(days=365) <= today:
        entry = {"debut": today.isoformat(), "total": 0.0}
        data["sites"][site_id] = entry
    return entry


@contextmanager
def portee(conversation: Compteur | None = None, site: str = ""):
    """Rattache les appels faits dans ce bloc à une conversation et à un site."""
    t1, t2 = _conversation.set(conversation), _site.set(site)
    try:
        yield
    finally:
        _conversation.reset(t1)
        _site.reset(t2)


def set_site(site_id: str) -> None:
    """Le site est connu en cours de travail (nouveau site créé dans la conversation)."""
    _site.set(site_id)


def jour_total() -> float:
    data = _load()
    return data.get("jour", {}).get("total", 0.0) if data.get("jour", {}).get("date") == _today() else 0.0


def site_total(site_id: str) -> float:
    with _lock:
        data = _load()
        entry = data.get("sites", {}).get(site_id)
    if not entry:
        return 0.0
    debut = datetime.date.fromisoformat(entry["debut"])
    return entry["total"] if debut + datetime.timedelta(days=365) > datetime.date.today() else 0.0


def verifier(conversation: Compteur | None = None, site: str | None = None) -> None:
    """Lève BudgetDepasse si un plafond est atteint (avant de lancer un travail ou un appel)."""
    conversation = conversation if conversation is not None else _conversation.get()
    site = site if site is not None else _site.get()
    if config.BUDGET_JOUR_USD > 0 and jour_total() >= config.BUDGET_JOUR_USD:
        raise BudgetDepasse("jour")
    if conversation is not None and config.BUDGET_CONVERSATION_USD > 0 \
            and conversation.total >= config.BUDGET_CONVERSATION_USD:
        raise BudgetDepasse("conversation")
    if site and config.BUDGET_SITE_AN_USD > 0 and site_total(site) >= config.BUDGET_SITE_AN_USD:
        raise BudgetDepasse("site")


def reserve_atteinte() -> bool:
    """Part du budget du jour gardée pour les clients qui ont déjà un site : atteinte ?"""
    if config.BUDGET_JOUR_USD <= 0 or config.BUDGET_RESERVE_CLIENTS <= 0:
        return False
    return jour_total() >= config.BUDGET_JOUR_USD * (1 - min(config.BUDGET_RESERVE_CLIENTS, 1))


def record(model: str, usage) -> float:
    """Ajoute le coût d'un appel aux compteurs ; alerte aux seuils du budget du jour."""
    amount = cout(model, usage)
    conv, site = _conversation.get(), _site.get()
    if conv is not None:
        conv.total += amount
    crossed = None
    with _lock:
        data = _load()
        today = datetime.date.today()
        day = data.get("jour") or {}
        if day.get("date") != today.isoformat():
            day = {"date": today.isoformat(), "total": 0.0, "alertes": []}
        before = day["total"]
        day["total"] = before + amount
        if config.BUDGET_JOUR_USD > 0:
            for seuil in SEUILS_ALERTE:
                limit = seuil * config.BUDGET_JOUR_USD
                if before < limit <= day["total"] and seuil not in day["alertes"]:
                    day["alertes"].append(seuil)
                    crossed = seuil
        data["jour"] = day
        history = data.setdefault("historique", {})
        history[today.isoformat()] = round(day["total"], 4)
        for old in sorted(history)[:-60]:  # 60 jours gardés
            del history[old]
        if site:
            entry = _site_entry(data, site, today)
            entry["total"] += amount
        _save(data)
    if crossed is not None:
        from . import alertes

        alertes.alert(f"Budget IA du jour : {int(crossed * 100)} % atteint",
                      f"Dépensé aujourd'hui : {day['total']:.2f} $ sur {config.BUDGET_JOUR_USD:.2f} $."
                      + ("\nPlus de nouvelle conversation ni d'appel à l'IA jusqu'à demain (YOUPII_BUDGET_JOUR_USD)."
                         if crossed >= 1 else ""),
                      key=f"budget-{today.isoformat()}-{crossed}")
    return amount
