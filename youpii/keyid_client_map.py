"""Autorité root-only key-id → ISPConfig client_id (Option 2, désignée).

Fichier : /etc/youpii/keyid-client.map (0600 root:root ; dir 0700)
Format  : une ligne ``key-id:client_id`` (entier > 0) ; # commentaires ; lignes vides ignorées.

Producteur : provision.py après client_add ISPConfig (upsert atomique, fail-closed).
Consommateur : youpii-sync-principals uniquement (hors forced-command SSH).

Ne pas inventer d'autre chemin / env / table. Absent ou corrupt → SyncError / ProvisionError.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

KEY_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

KEYID_CLIENT_MAP = Path("/etc/youpii/keyid-client.map")
KEYID_CLIENT_MAP_DIR = Path("/etc/youpii")


class KeyidClientMapError(RuntimeError):
    """Map absente, corrupt, ou écriture refusée (fail-closed)."""


def _parse_line(raw: str, *, lineno: int) -> tuple[str, int] | None:
    line = raw.strip()
    if not line or line.startswith("#"):
        return None
    if ":" not in line:
        raise KeyidClientMapError(f"corrupt keyid-client.map line {lineno}: missing ':'")
    key_id, _, rest = line.partition(":")
    key_id = key_id.strip()
    rest = rest.strip()
    if not KEY_ID_RE.fullmatch(key_id):
        raise KeyidClientMapError(f"corrupt keyid-client.map line {lineno}: invalid key-id")
    if not rest or not rest.isdigit():
        raise KeyidClientMapError(f"corrupt keyid-client.map line {lineno}: invalid client_id")
    client_id = int(rest)
    if client_id <= 0:
        raise KeyidClientMapError(f"corrupt keyid-client.map line {lineno}: client_id must be > 0")
    return key_id, client_id


def load_keyid_client_map(path: Path = KEYID_CLIENT_MAP) -> dict[str, int]:
    """Lit la map ; fail-closed si absente, vide ou corrupt."""
    if not path.is_file():
        raise KeyidClientMapError(
            f"keyid-client.map missing: {path} — refusing (fail-closed)"
        )
    mapping: dict[str, int] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        parsed = _parse_line(raw, lineno=lineno)
        if parsed is None:
            continue
        key_id, client_id = parsed
        if key_id in mapping:
            raise KeyidClientMapError(f"corrupt keyid-client.map: duplicate key-id {key_id!r}")
        mapping[key_id] = client_id
    if not mapping:
        raise KeyidClientMapError(
            f"keyid-client.map empty: {path} — refusing (fail-closed)"
        )
    return mapping


def format_map_lines(mapping: dict[str, int]) -> str:
    """Sérialise key-id → client_id (ordre stable)."""
    lines = [f"{key}:{mapping[key]}" for key in sorted(mapping)]
    return "\n".join(lines) + ("\n" if lines else "")


def upsert_keyid_client_map(
    key_id: str,
    client_id: int,
    path: Path = KEYID_CLIENT_MAP,
    *,
    require_root: bool = True,
) -> None:
    """Écrit ou met à jour une ligne ``key-id:client_id`` (atomique, 0600, fail-closed).

    require_root=True (défaut) : refuse si euid != 0. Les tests injectent un path
    temporaire avec require_root=False.
    """
    key_id = (key_id or "").strip()
    if not KEY_ID_RE.fullmatch(key_id):
        raise KeyidClientMapError(f"invalid key-id for map upsert: {key_id!r}")
    try:
        cid = int(client_id)
    except (TypeError, ValueError) as err:
        raise KeyidClientMapError(f"invalid client_id for key-id {key_id!r}") from err
    if cid <= 0:
        raise KeyidClientMapError(f"invalid client_id for key-id {key_id!r}")

    if require_root and os.geteuid() != 0:
        raise KeyidClientMapError(
            "keyid-client.map upsert requires root (fail-closed)"
        )

    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    # Ne chmod que le répertoire d'autorité /etc/youpii (jamais /tmp, etc.).
    if parent.resolve() == KEYID_CLIENT_MAP_DIR.resolve():
        os.chmod(parent, 0o700)

    mapping: dict[str, int] = {}
    if path.is_file():
        # Relecture stricte : corrupt existant → refuse d'écraser à l'aveugle.
        mapping = load_keyid_client_map(path)
    mapping[key_id] = cid

    payload = format_map_lines(mapping).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".keyid-client.map.", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o600)
        os.rename(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
