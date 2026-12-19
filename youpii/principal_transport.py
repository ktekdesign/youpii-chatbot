"""Transport sécurisé du Principal via fichier temporaire root-only.

Opérations relatives à un dirfd. Tous les open utilisent O_CLOEXEC.
Échec explicite si O_CLOEXEC est indisponible.

Analyse des courses :
- open + fstat + read + unlink sont séquentiels sur le même dirfd.
- Un processus non privilégié ne peut pas substituer le fichier entre open et read
  car le dirfd est détenu et le répertoire est 0700 root.
- Un processus root concurrent peut toujours remplacer ou supprimer le fichier
  (limite intrinsèque face aux processus privilégiés).

Hypothèses de confiance sur /run :
- /run est un tmpfs monté par systemd, root-owned, non substituable par un utilisateur non root.
- Les parents (/run/youpii) doivent être créés root 0700 par le wrapper.

BLOCAGE DÉFINITIF : voir docs/security/ssh-principal-blocking.md.
"""

from __future__ import annotations

import json
import os
import re
import stat
import secrets
from typing import Any

from .ssh_dispatcher import Principal, SITE_ID_RE, parse_unix_map

PRINCIPAL_DIR = "/run/youpii/principals"

if not hasattr(os, "O_CLOEXEC"):
    raise RuntimeError("O_CLOEXEC is required for secure principal transport")

O_CLOEXEC = os.O_CLOEXEC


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
        parent_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | O_CLOEXEC)
    except OSError:
        return None
    try:
        if not _verify_dir_fd(parent_fd):
            return None
        try:
            fd = os.open("principals", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | O_CLOEXEC, dir_fd=parent_fd)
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
    """Généré uniquement côté wrapper (serveur)."""
    return secrets.token_urlsafe(24)


def read_principal_once(session_id: str) -> Principal | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", session_id):
        return None
    dirfd = _open_dir()
    if dirfd is None:
        return None
    try:
        try:
            fd = os.open(f"{session_id}.json", os.O_RDONLY | os.O_NOFOLLOW | O_CLOEXEC, dir_fd=dirfd)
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
            try:
                data = json.loads(raw.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return None
            if not isinstance(data, dict):
                return None
            fp = data.get("ssh_key_fp", "")
            tenant = data.get("tenant_id", "")
            sites = data.get("allowed_sites", [])
            # Empreinte SSH (SHA256:…) ou identifiant opaque key-id (lettres, chiffres, :_-).
            if not (isinstance(fp, str) and re.fullmatch(r"[A-Za-z0-9:_-]+={0,2}", fp)):
                return None

            if not (isinstance(tenant, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", tenant)):
                return None
            if not (isinstance(sites, list) and sites and all(isinstance(s, str) and SITE_ID_RE.fullmatch(s) for s in sites)):
                return None
            allowed = frozenset(sites)
            raw_map = data.get("unix_map")
            if raw_map is None:
                # Ancien payload sans unix_map : Principal utilisable pour auth,
                # mais resolve_site restera fail-closed (entrée manquante).
                unix_map: frozenset[tuple[str, str]] = frozenset()
            else:
                try:
                    unix_map = parse_unix_map(raw_map, allowed)
                except ValueError:
                    return None
            return Principal(
                ssh_key_fingerprint=fp,
                tenant_id=tenant,
                allowed_site_ids=allowed,
                unix_map=unix_map,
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
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | O_CLOEXEC,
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
                "unix_map": {
                    sid: user
                    for sid, user in sorted(principal.unix_map, key=lambda p: p[0])
                },
            }).encode("utf-8")
            if not _write_all(fd, payload):
                return False
            os.fsync(fd)
            return True
        finally:
            os.close(fd)
    finally:
        os.close(dirfd)
