"""Secrets de Youpi (clés d'API, mots de passe, jetons).

Sur le serveur, chaque secret est un fichier de /run/secrets/<NOM>, déchiffré au démarrage
par le service youpi-secrets (systemd-creds, voir deploy/secrets/) et lisible seulement par
l'utilisateur de Youpi. Les
secrets ne sont donc pas dans les variables d'environnement du conteneur (ni dans
« docker inspect », ni chez les programmes lancés par Youpi, ni dans les rapports d'erreur).

Ordre de lecture : fichier indiqué par <NOM>_FILE, puis /run/secrets/<NOM>
(YOUPII_SECRETS_DIR), puis la variable d'environnement <NOM> (développement, tests).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("youpii.coffre")

# Secrets connus : seuls ces noms sont lus dans le dossier des secrets.
SECRETS = (
    "ANTHROPIC_API_KEY",
    "PIXABAY_API_KEY",
    "PEXELS_API_KEY",
    "YOUPII_ISPC_USER",
    "YOUPII_ISPC_PASSWORD",
    "YOUPII_PRINCIPALS_DB_PASSWORD",
    "YOUPII_CF_TOKEN",
    "YOUPII_SMTP_PASSWORD",
    "YOUPII_TELEGRAM_TOKEN",
    "YOUPII_TURNSTILE_SECRET",
    "YOUPII_SENTRY_DSN",
    "YOUPII_WEB_CODE",
    "YOUPII_FEDAPAY_SECRET_KEY",
    "YOUPII_FEDAPAY_WEBHOOK_SECRET",
)


def _dir() -> Path:
    return Path(os.environ.get("YOUPII_SECRETS_DIR", "/run/secrets"))


def _read(path: Path) -> str | None:
    """Lit un fichier secret. ``None`` si absent ; lève si illisible (droits)."""
    try:
        return path.read_text(encoding="utf-8").strip()
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return None
    except PermissionError as err:
        # Fail-closed : un fichier présent mais illisible ne doit pas basculer
        # silencieusement sur l'environnement (doit être uid 10001, mode 0400).
        log.error("secret illisible (droits) : %s", path)
        raise RuntimeError(f"secret illisible (droits) : {path}") from err


def lire(name: str, default: str = "") -> str:
    """Valeur d'un secret (chaîne vide s'il n'est réglé nulle part).

    Fichier présent dans le coffre mais illisible (PermissionError) → RuntimeError
    (fail-closed), y compris pour ``YOUPII_PRINCIPALS_DB_PASSWORD``.
    """
    explicit = os.environ.get(f"{name}_FILE")
    if explicit:
        value = _read(Path(explicit))
        if value is None:
            raise RuntimeError(f"{name}_FILE pointe vers un fichier introuvable : {explicit}")
        return value
    if name in SECRETS:
        value = _read(_dir() / name)
        if value:
            return value
    return os.environ.get(name, default).strip()


def tous() -> dict[str, str]:
    """Secrets connus qui ont une valeur."""
    return {name: v for name in SECRETS if (v := lire(name))}
