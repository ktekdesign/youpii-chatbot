"""Transport sécurisé du Principal via fichier temporaire root-only.

Le wrapper SSH écrit un fichier unique par session dans un répertoire root-owned.
Le dispatcher le lit une seule fois avec O_NOFOLLOW puis le supprime.
Aucune variable d'environnement client n'est consultée pour l'identité.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import uuid
from pathlib import Path
from typing import Any

from .ssh_dispatcher import Principal, SITE_ID_RE

# Répertoire root-owned, non inscriptible par d'autres (doit être créé par le wrapper).
PRINCIPAL_DIR = Path("/run/youpii/principals")


def _validate_principal_file(path: Path) -> dict[str, Any] | None:
    """Lit et valide le fichier. Retourne None si invalide."""
    try:
        # O_NOFOLLOW : refuse les symlinks
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        # Doit être un fichier régulier, owner root, mode 0600
        if not stat.S_ISREG(st.st_mode):
            return None
        if st.st_uid != 0:
            return None
        if (st.st_mode & 0o777) != 0o600:
            return None
        raw = os.read(fd, 4096)
        if len(raw) >= 4096:
            return None
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            return None
        fp = data.get("ssh_key_fp", "")
        tenant = data.get("tenant_id", "")
        sites = data.get("allowed_sites", [])
        if not isinstance(fp, str) or not re.fullmatch(r"[A-Za-z0-9:]+={0,2}", fp):
            return None
        if not isinstance(tenant, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", tenant):
            return None
        if not isinstance(sites, list) or not sites:
            return None
        if not all(isinstance(s, str) and SITE_ID_RE.fullmatch(s) for s in sites):
            return None
        return {
            "ssh_key_fingerprint": fp,
            "tenant_id": tenant,
            "allowed_site_ids": frozenset(sites),
        }
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return None
    finally:
        os.close(fd)


def read_principal_once(session_id: str) -> Principal | None:
    """Lit le Principal du fichier de session et le supprime, même en cas d'erreur."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", session_id):
        return None
    path = PRINCIPAL_DIR / f"{session_id}.json"
    try:
        data = _validate_principal_file(path)
    finally:
        # Suppression garantie
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    if data is None:
        return None
    return Principal(**data)


def write_principal_for_session(session_id: str, principal: Principal) -> bool:
    """Écrit le Principal pour une session (utilisé par le wrapper, root uniquement)."""
    if os.geteuid() != 0:
        return False
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", session_id):
        return False
    PRINCIPAL_DIR.mkdir(parents=True, exist_ok=True)
    # S'assurer que le répertoire est root-owned et non inscriptible par d'autres
    os.chmod(PRINCIPAL_DIR, 0o700)
    path = PRINCIPAL_DIR / f"{session_id}.json"
    # Création exclusive
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return False
    try:
        payload = json.dumps({
            "ssh_key_fp": principal.ssh_key_fingerprint,
            "tenant_id": principal.tenant_id,
            "allowed_sites": sorted(principal.allowed_site_ids),
        }).encode("utf-8")
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)
    return True
