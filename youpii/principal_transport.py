"""Transport sécurisé du Principal via fichier temporaire root-only.

Opérations relatives à un dirfd. Répertoire et parents vérifiés.
Fichier validé : bits spéciaux, st_nlink == 1, écriture non nulle.

BLOCAGE DÉFINITIF :
Aucune source authoritative existante ne permet de résoudre
key-id / fingerprint → tenant_id → sites autorisés.
ISPConfig est une API externe non consultable de façon sécurisée
par le dispatcher sans credentials et surface supplémentaire.
Aucune configuration locale (authorized_keys, fichiers root) ne mappe
une clé SSH à un tenant.

Prérequis d'intégration future (non implémentés) :
- command= distinct par clé dans authorized_keys fournissant un key-id statique
- source serveur root-only (fichier ou socket) mapant key-id → tenant + sites
- wrapper écrivant le Principal après authentification OpenSSH
Tant que ces éléments n'existent pas, resolve_site reste fail-closed.
"""

from __future__ import annotations

import json
import os
import re
import stat
import secrets
from typing import Any

from .ssh_dispatcher import Principal, SITE_ID_RE

PRINCIPAL_DIR = "/run/youpii/principals"


def _verify_dir_fd(fd: int) -> bool:
    try:
        st = os.fstat(fd)
    except OSError:
        return False
    if st.st_uid != 0:
        return False
    mode = st.st_mode
    if not stat.S_ISDIR(mode):
        return False
    if (mode & 0o777) != 0o700:
        return False
    if mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX):
        return False
    return True


def _open_dir() -> int | None:
    parent = os.path.dirname(PRINCIPAL_DIR)
    try:
        parent_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        if not _verify_dir_fd(parent_fd):
            return None
        try:
            fd = os.open("principals", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
        except OSError:
            return None
        if not _verify_dir_fd(fd):
            os.close(fd)
            return None
        return fd
    finally:
        os.close(parent_fd)


def _read_all(fd: int, limit: int = 4096) -> bytes | None:
    data = b""
    while len(data) < limit:
        try:
            chunk = os.read(fd, limit - len(data))
        except OSError:
            return None
        if not chunk:
            break
        data += chunk
    if len(data) >= limit or not data:
        return None
    return data


def _write_all(fd: int, payload: bytes) -> bool:
    if not payload:
        return False
    view = memoryview(payload)
    while view:
        try:
            n = os.write(fd, view)
        except OSError:
            return False
        if n == 0:
            return False
        view = view[n:]
    return True


def generate_session_id() -> str:
    return secrets.token_urlsafe(24)


def read_principal_once(session_id: str) -> Principal | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", session_id):
        return None
    dirfd = _open_dir()
    if dirfd is None:
        return None
    try:
        try:
            fd = os.open(f"{session_id}.json", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dirfd)
        except OSError:
            return None
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                return None
            if st.st_uid != 0:
                return None
            if (st.st_mode & 0o777) != 0o600:
                return None
            if st.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX):
                return None
            if st.st_nlink != 1:
                return None
            raw = _read_all(fd)
            if raw is None:
                return None
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                return None
            fp = data.get("ssh_key_fp", "")
            tenant = data.get("tenant_id", "")
            sites = data.get("allowed_sites", [])
            if not (isinstance(fp, str) and re.fullmatch(r"[A-Za-z0-9:]+={0,2}", fp)):
                return None
            if not (isinstance(tenant, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", tenant)):
                return None
            if not (isinstance(sites, list) and sites and all(isinstance(s, str) and SITE_ID_RE.fullmatch(s) for s in sites)):
                return None
            return Principal(
                ssh_key_fingerprint=fp,
                tenant_id=tenant,
                allowed_site_ids=frozenset(sites),
            )
        finally:
            os.close(fd)
            try:
                os.unlink(f"{session_id}.json", dir_fd=dirfd)
            except OSError:
                pass
    finally:
        os.close(dirfd)


def write_principal_for_session(session_id: str, principal: Principal) -> bool:
    if os.geteuid() != 0:
        return False
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", session_id):
        return False
    dirfd = _open_dir()
    if dirfd is None:
        return False
    try:
        try:
            fd = os.open(
                f"{session_id}.json",
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=dirfd,
            )
        except FileExistsError:
            return False
        try:
            payload = json.dumps({
                "ssh_key_fp": principal.ssh_key_fingerprint,
                "tenant_id": principal.tenant_id,
                "allowed_sites": sorted(principal.allowed_site_ids),
            }).encode("utf-8")
            if not _write_all(fd, payload):
                return False
            os.fsync(fd)
            return True
        finally:
            os.close(fd)
    finally:
        os.close(dirfd)
