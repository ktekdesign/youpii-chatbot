"""Bootstrap Principal depuis /etc/youpii/principals.json (appelé par le wrapper root).

Uniquement lorsque --key-id vient de authorized_keys command= (jamais du client).
Lit le registre root-only, écrit le fichier session via principal_transport, puis
le wrapper exécute garde_ssh.py (défaut) ou ssh_dispatcher si cutover ON
(voir youpii.ssh_cutover / deploy/youpi-ssh-garde).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from .principal_transport import write_principal_for_session
from .ssh_dispatcher import Principal, SITE_ID_RE, parse_unix_map

REGISTRY_PATH = Path("/etc/youpii/principals.json")
KEY_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
FP_RE = re.compile(r"^[A-Za-z0-9:_-]+={0,2}$")


def load_entry(key_id: str, registry_path: Path = REGISTRY_PATH) -> dict:
    if not KEY_ID_RE.fullmatch(key_id):
        raise ValueError("invalid key-id")
    if os.geteuid() != 0:
        raise PermissionError("must be root")
    try:
        st = registry_path.stat()
    except OSError as err:
        raise FileNotFoundError(f"registry missing: {registry_path}") from err
    if st.st_uid != 0:
        raise PermissionError("registry must be root-owned")
    if (st.st_mode & 0o077) != 0:
        raise PermissionError("registry must not be group/world accessible")
    raw = registry_path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as err:
        raise ValueError("registry invalid JSON") from err
    if not isinstance(data, dict):
        raise ValueError("registry root must be object")
    entry = data.get(key_id)
    if not isinstance(entry, dict):
        raise KeyError(f"unknown key-id: {key_id}")
    return entry


def principal_from_entry(key_id: str, entry: dict) -> Principal:
    tenant = entry.get("tenant_id", "")
    sites = entry.get("allowed_sites", [])
    fp = entry.get("ssh_key_fp") or key_id
    if not isinstance(tenant, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", tenant):
        raise ValueError("invalid tenant_id in registry")
    if not isinstance(sites, list) or not sites:
        raise ValueError("allowed_sites missing/empty")
    if not all(isinstance(s, str) and SITE_ID_RE.fullmatch(s) for s in sites):
        raise ValueError("invalid allowed_sites")
    if not isinstance(fp, str) or not FP_RE.fullmatch(fp):
        raise ValueError("invalid ssh_key_fp")
    allowed = frozenset(sites)
    # Autorité unique : unix_map du registre root (principals.json / sync ISPConfig).
    # Absent / corrupt / incomplet → ValueError (fail-closed ; pas d'invention).
    try:
        unix_map = parse_unix_map(entry.get("unix_map"), allowed)
    except ValueError as err:
        raise ValueError(f"invalid unix_map in registry: {err}") from err
    return Principal(
        ssh_key_fingerprint=fp,
        tenant_id=tenant,
        allowed_site_ids=allowed,
        unix_map=unix_map,
    )


def write_from_key_id(
    key_id: str,
    session_id: str,
    *,
    registry_path: Path = REGISTRY_PATH,
) -> bool:
    if not SESSION_ID_RE.fullmatch(session_id):
        return False
    entry = load_entry(key_id, registry_path)
    principal = principal_from_entry(key_id, entry)
    return write_principal_for_session(session_id, principal)


def ensure_principal_dir() -> None:
    """Crée /run/youpii/principals 0700 root si besoin (parents inclus)."""
    run_youpii = Path("/run/youpii")
    principals = Path("/run/youpii/principals")
    run_youpii.mkdir(parents=True, exist_ok=True)
    os.chmod(run_youpii, 0o700)
    principals.mkdir(exist_ok=True)
    os.chmod(principals, 0o700)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write session Principal from principals.json")
    parser.add_argument("--key-id", required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--registry", default=str(REGISTRY_PATH))
    args = parser.parse_args(argv)
    try:
        ensure_principal_dir()
        ok = write_from_key_id(args.key_id, args.session_id, registry_path=Path(args.registry))
    except (OSError, ValueError, KeyError, PermissionError) as err:
        print(f"write-session-principal: {err}", file=sys.stderr)
        return 1
    if not ok:
        print("write-session-principal: write failed", file=sys.stderr)
        return 1
    return 0
