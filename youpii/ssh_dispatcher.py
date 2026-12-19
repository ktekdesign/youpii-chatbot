"""Dispatcher SSH sécurisé pour le provisioning Youpii.

Protocole JSON strict sur stdin. Aucune commande shell libre.
L'identité site ↔ utilisateur Unix est résolue côté serveur à partir du contexte SSH.
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = 1
MAX_PAYLOAD_BYTES = 64 * 1024
MAX_JSON_DEPTH = 8

OPERATIONS = {
    "site.inspect",
    "site.prepare",
    "file.write",
    "wordpress.install",
    "wordpress.manage",
    "theme.install",
    "site.finalize",
}

OPERATION_PARAMS: dict[str, dict[str, type]] = {
    "site.inspect": {},
    "site.prepare": {},
    "file.write": {},
    "wordpress.install": {},
    "wordpress.manage": {},
    "theme.install": {},
    "site.finalize": {},
}

SITE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
# Aligné sur principals_sync.UNIX_USER_RE (system_user ISPConfig).
UNIX_USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")

# Gate staging reversible — défaut OFF (prod reste fail-closed).
# Lift staging : touch /etc/youpii/allow-resolve-site
# Rollback     : rm -f /etc/youpii/allow-resolve-site
RESOLVE_SITE_GATE_PATH = Path("/etc/youpii/allow-resolve-site")


@dataclass(frozen=True)
class Principal:
    """Identité authentifiée fournie exclusivement par le wrapper SSH via fichier session."""
    ssh_key_fingerprint: str
    tenant_id: str
    allowed_site_ids: frozenset[str]
    # Paires (site_id, unix_user) issues du registre root (/etc/youpii/principals.json).
    # Jamais inventées ; vides ⇒ resolve_site refuse même si le gate est ON.
    unix_map: frozenset[tuple[str, str]] = frozenset()

    def can_access(self, site_id: str) -> bool:
        return site_id in self.allowed_site_ids

    def unix_user_for(self, site_id: str) -> str | None:
        for sid, user in self.unix_map:
            if sid == site_id:
                return user
        return None


def _error(code: str, request_id: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"success": False, "error": code}
    if request_id:
        body["request_id"] = request_id
    return body


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    seen = set()
    result = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError("duplicate key")
        seen.add(key)
        result[key] = value
    return result


def _check_depth(obj: Any, depth: int = 0) -> None:
    if depth > MAX_JSON_DEPTH:
        raise ValueError("max depth exceeded")
    if isinstance(obj, dict):
        for v in obj.values():
            _check_depth(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _check_depth(v, depth + 1)


def _unix_user_shape_ok(unix_user: str) -> bool:
    if not isinstance(unix_user, str) or not unix_user:
        return False
    if not UNIX_USER_RE.fullmatch(unix_user):
        return False
    # Défense en profondeur hors regex (traversal / séparateurs).
    if "/" in unix_user or "\\" in unix_user or ".." in unix_user:
        return False
    return True


def parse_unix_map(
    raw: Any,
    allowed_sites: frozenset[str] | set[str],
) -> frozenset[tuple[str, str]]:
    """Valide strictement unix_map du registre / transport (fail-closed).

    Exige : dict non vide, clés = site_ids autorisés (couverture exacte),
    valeurs = system_user Unix sûrs. Refuse types / clés étrangères / vides.
    """
    if not isinstance(raw, dict):
        raise ValueError("invalid unix_map type")
    if not raw:
        raise ValueError("unix_map empty")
    allowed = frozenset(allowed_sites)
    if not allowed:
        raise ValueError("allowed_sites empty for unix_map")
    out: dict[str, str] = {}
    for key, value in raw.items():
        if type(key) is not str or not SITE_ID_RE.fullmatch(key):
            raise ValueError("invalid unix_map site_id")
        if key not in allowed:
            raise ValueError("unix_map site_id not in allowed_sites")
        if type(value) is not str or not _unix_user_shape_ok(value):
            raise ValueError("invalid unix_map unix_user")
        if key in out:
            raise ValueError("duplicate unix_map site_id")
        out[key] = value
    if frozenset(out) != allowed:
        raise ValueError("unix_map incomplete for allowed_sites")
    return frozenset(out.items())


def resolve_site_gate_enabled(*, gate_path: Path | None = None) -> bool:
    """True seulement si le flag staging root-only est présent."""
    path = RESOLVE_SITE_GATE_PATH if gate_path is None else gate_path
    try:
        return path.is_file()
    except OSError:
        return False


def resolve_site(
    site_id: str,
    principal: Principal,
    *,
    gate_path: Path | None = None,
) -> dict[str, Any]:
    """Résout site_id → unix_user via unix_map du Principal (autorité registre).

    Conditions (toutes obligatoires) :
    1. gate staging ``/etc/youpii/allow-resolve-site`` présent (sinon fail-closed) ;
    2. ``principal.can_access(site_id)`` ;
    3. entrée ``unix_map`` valide pour ce site_id (forme stricte, pas d'invention).

    Autorité : uniquement le ``unix_map`` déjà porté par le Principal (écrit depuis
    ``/etc/youpii/principals.json`` par le wrapper root). Aucune autre source.
    """
    if not isinstance(principal, Principal):
        raise PermissionError("invalid principal type")
    if not isinstance(site_id, str) or not SITE_ID_RE.fullmatch(site_id):
        raise PermissionError("invalid site_id")
    if not principal.can_access(site_id):
        raise PermissionError("site not authorized for this principal")
    if not resolve_site_gate_enabled(gate_path=gate_path):
        raise PermissionError("server-side site registry not available")
    unix_user = principal.unix_user_for(site_id)
    if unix_user is None:
        raise PermissionError("unix_map entry missing for site")
    if not _unix_user_shape_ok(unix_user):
        raise PermissionError("invalid unix_map entry")
    return {"site_id": site_id, "unix_user": unix_user}


def _validate_params(operation: str, params: Any) -> str | None:
    if not isinstance(params, dict):
        return "invalid_params_type"
    schema = OPERATION_PARAMS.get(operation, {})
    if set(params) - set(schema):
        return "unknown_param"
    return None


def handle(request: dict[str, Any], principal: Principal | None = None) -> dict[str, Any]:
    if not isinstance(request, dict):
        return _error("invalid_request")

    required = {"version", "request_id", "operation", "site_id", "params"}
    if set(request) != required:
        return _error("invalid_schema")

    version = request["version"]
    if type(version) is not int or version != PROTOCOL_VERSION:
        return _error("unsupported_version")

    request_id = request["request_id"]
    if not isinstance(request_id, str) or len(request_id) > 64:
        return _error("invalid_request_id")
    try:
        parsed = uuid.UUID(request_id)
        if str(parsed) != request_id:
            return _error("invalid_request_id")
    except ValueError:
        return _error("invalid_request_id")

    operation = request["operation"]
    if not isinstance(operation, str) or operation not in OPERATIONS:
        return _error("unknown_operation", request_id)

    site_id = request["site_id"]
    if not isinstance(site_id, str) or not SITE_ID_RE.fullmatch(site_id):
        return _error("invalid_site_id", request_id)

    params_err = _validate_params(operation, request["params"])
    if params_err:
        return _error(params_err, request_id)

    if not isinstance(principal, Principal):
        return _error("unauthenticated", request_id)

    try:
        site = resolve_site(site_id, principal)
    except PermissionError:
        return _error("site_resolution_failed", request_id)
    except Exception:
        return _error("site_resolution_failed", request_id)

    # Handlers métier minimaux derrière resolve_site (gates inchangés).
    # site.inspect : preuve de résolution (site_id + unix_user).
    # site.prepare : 2e handler — même autorité ; marque préparation sans FS/shell.
    if operation == "site.inspect":
        return {
            "success": True,
            "request_id": request_id,
            "site_id": site["site_id"],
            "unix_user": site["unix_user"],
        }

    if operation == "site.prepare":
        return {
            "success": True,
            "request_id": request_id,
            "site_id": site["site_id"],
            "unix_user": site["unix_user"],
            "prepared": True,
        }

    return {
        "success": False,
        "error": "not_implemented",
        "request_id": request_id,
    }


def parse_request(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_PAYLOAD_BYTES:
        raise ValueError("payload_too_large")
    try:
        text = raw.decode("utf-8")
        request = json.loads(text, object_pairs_hook=_reject_duplicate_keys)
        _check_depth(request)
        return request
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as err:
        raise ValueError("invalid_json") from err


def _env_i_cleanup() -> None:
    """Simule env -i : ne conserve que le strict minimum, ignore toutes les YOUPI_*."""
    keep = {"PATH", "LANG", "LC_ALL"}
    for k in list(os.environ):
        if k not in keep:
            del os.environ[k]


def main() -> None:
    # Capture avant scrub env : YOUPI_SESSION_ID est posé uniquement par le wrapper.
    session_id = os.environ.get("YOUPI_SESSION_ID", "")
    _env_i_cleanup()
    try:
        raw = sys.stdin.buffer.read(MAX_PAYLOAD_BYTES + 1)
        request = parse_request(raw)
    except ValueError as err:
        code = str(err) if str(err) in ("payload_too_large", "invalid_json") else "invalid_json"
        print(json.dumps(_error(code)))
        sys.exit(1)

    # Identité uniquement via fichier session écrit par le wrapper root.
    from . import principal_transport
    principal = principal_transport.read_principal_once(session_id) if session_id else None

    response = handle(request, principal)
    print(json.dumps(response, ensure_ascii=False))
    sys.exit(0 if response.get("success") else 1)


if __name__ == "__main__":
    main()
