"""Sauvegarde des conversations du chat, pour qu'un redémarrage (mise à jour, panne) ne coupe
personne. Avec YOUPII_REDIS_URL (Redis dédié, socket Unix dans le dossier des données),
chaque conversation y est enregistrée et expire après 24 h d'inactivité. Sans réglage :
mémoire seulement, comme avant."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict

log = logging.getLogger(__name__)
PREFIX = "youpi:conversation:"


class MemoryStore:
    def __init__(self):
        self.data: dict[str, str] = {}

    def load(self, sid: str) -> dict | None:
        raw = self.data.get(sid)
        return json.loads(raw) if raw else None

    def save(self, sid: str, state: dict, ttl: int) -> None:
        self.data[sid] = json.dumps(state, ensure_ascii=False)

    def delete(self, sid: str) -> None:
        self.data.pop(sid, None)


class RedisStore:
    def __init__(self, url: str):
        import redis

        self.redis = redis.Redis.from_url(url, socket_timeout=3, socket_connect_timeout=3)

    def load(self, sid: str) -> dict | None:
        try:
            raw = self.redis.get(PREFIX + sid)
        except Exception as err:  # noqa: BLE001 - Redis absent : la conversation est perdue, pas le chat
            log.error("Redis illisible : %s", type(err).__name__)
            return None
        return json.loads(raw) if raw else None

    def save(self, sid: str, state: dict, ttl: int) -> None:
        self.redis.set(PREFIX + sid, json.dumps(state, ensure_ascii=False), ex=ttl)

    def delete(self, sid: str) -> None:
        try:
            self.redis.delete(PREFIX + sid)
        except Exception:  # noqa: BLE001
            pass


def store_from_env():
    url = os.environ.get("YOUPII_REDIS_URL", "").strip()
    return RedisStore(url) if url else None


# Champs d'une conversation gardés tels quels (texte, nombres, listes, dictionnaires).
PLAIN = ("etat", "adresse", "publication_etape", "emails_etape", "email_cible", "langue", "occupe",
         "messages", "site_id", "version", "en_ligne", "tours", "compte", "emails_verifies",
         "compte_etape", "sites_proposes", "consentement", "vu", "depense", "hors_sujet", "utm", "paiements", "pro", "etat_avant", "verifs_domaine")


def dump(s, boot: str) -> dict:
    state = {k: getattr(s, k) for k in PLAIN}
    state["boot"] = boot  # processus qui a écrit : un travail « occupé » d'un autre processus est perdu
    state["code"] = asdict(s.code) if s.code is not None else None
    interview = s.interview
    state["interview"] = interview.to_state() if hasattr(interview, "to_state") else None
    return state


def restore(sid: str, state: dict, boot: str, make_interview, restore_interview, session_cls, code_cls):
    s = session_cls(id=sid)
    for k in PLAIN:
        if k in state:
            setattr(s, k, state[k])
    if state.get("code"):
        s.code = code_cls(**state["code"])
    if state.get("interview") is not None:
        s.interview = restore_interview(state["interview"])
    else:
        s.interview = make_interview()
    interrupted = s.occupe and state.get("boot") != boot
    if interrupted:
        s.occupe = False
    return s, interrupted
