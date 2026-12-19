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


@dataclass(frozen=True)
class Principal:
    """Identité authentifiée fournie exclusivement par le wrapper SSH via fichier session."""
    ssh_key_fingerprint: str
    tenant_id: str
    allowed_site_ids: frozenset[str]

    def can_access(self, site_id: str) -> bool:
        return site_id in self.allowed_site_ids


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


def resolve_site(site_id: str, principal: Principal) -> dict[str, Any]:
    """Fail-closed : aucune source authoritative site→Unix consommée ici.

    Même si /etc/youpii/principals.json contient unix_map (rempli par
    youpii-sync-principals depuis ISPConfig system_user), ce mapping N'EST PAS
    lu ni appliqué tant qu'il n'est pas prouvé séparément. Ne pas lever ce
    fail-closed dans ce module sans décision explicite.
    """
    if not isinstance(principal, Principal):
        raise PermissionError("invalid principal type")
    if not principal.can_access(site_id):
        raise PermissionError("site not authorized for this principal")
    # Intentionnel : pas de lecture de unix_map / ISPConfig ici.
    raise PermissionError("server-side site registry not available")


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
        resolve_site(site_id, principal)
    except PermissionError:
        return _error("site_resolution_failed", request_id)
    except Exception:
        return _error("site_resolution_failed", request_id)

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
