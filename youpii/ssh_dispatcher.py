"""Dispatcher SSH sécurisé pour le provisioning Youpii.

Protocole JSON strict sur stdin. Aucune commande shell libre.
L'identité site ↔ utilisateur Unix est résolue côté serveur à partir du contexte SSH.
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from typing import Any

PROTOCOL_VERSION = 1
MAX_PAYLOAD_BYTES = 64 * 1024
MAX_SITE_ID_LEN = 64

# Catalogue fermé des opérations (handlers non implémentés pour l'instant)
OPERATIONS = {
    "site.inspect",
    "site.prepare",
    "file.write",
    "wordpress.install",
    "wordpress.manage",
    "theme.install",
    "site.finalize",
}

# Schémas fermés de params par opération (pour l'instant vides ou minimaux)
OPERATION_PARAMS: dict[str, dict[str, type]] = {
    "site.inspect": {},
    "site.prepare": {},
    "file.write": {},          # à définir strictement plus tard
    "wordpress.install": {},
    "wordpress.manage": {},
    "theme.install": {},
    "site.finalize": {},
}

SITE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _error(code: str, request_id: str | None = None) -> dict[str, Any]:
    """Erreur générique. Les détails internes ne sont jamais renvoyés au client."""
    body: dict[str, Any] = {"success": False, "error": code}
    if request_id:
        body["request_id"] = request_id
    return body


def resolve_site(site_id: str, principal: dict[str, Any] | None = None) -> dict[str, Any]:
    """Résout site_id → contexte serveur.

    Le principal (identité SSH authentifiée) doit être fourni par le contexte serveur,
    jamais extrait du JSON client.
    """
    # TODO: implémenter la lecture du registre serveur + vérification d'appartenance tenant
    # Pour l'instant, on refuse toujours pour forcer l'implémentation sécurisée.
    raise PermissionError("resolve_site not implemented — server-side registry required")


def _validate_params(operation: str, params: Any) -> str | None:
    """Retourne un code d'erreur ou None si valide."""
    if not isinstance(params, dict):
        return "invalid_params_type"
    schema = OPERATION_PARAMS.get(operation, {})
    # Rejet des clés inconnues
    if set(params) - set(schema):
        return "unknown_param"
    # Pour l'instant aucun champ n'est autorisé dans les params
    return None


def handle(request: dict[str, Any], principal: dict[str, Any] | None = None) -> dict[str, Any]:
    """Point d'entrée principal. principal = contexte SSH serveur (jamais du client)."""
    if not isinstance(request, dict):
        return _error("invalid_request")

    # Clés exactes uniquement
    required = {"version", "request_id", "operation", "site_id", "params"}
    if set(request) != required:
        return _error("invalid_schema")

    # version : entier strict
    version = request["version"]
    if type(version) is not int or version != PROTOCOL_VERSION:
        return _error("unsupported_version")

    # request_id : UUID obligatoire
    request_id = request["request_id"]
    if not isinstance(request_id, str) or len(request_id) > 64:
        return _error("invalid_request_id")
    try:
        uuid.UUID(request_id)
    except ValueError:
        return _error("invalid_request_id")

    # operation
    operation = request["operation"]
    if not isinstance(operation, str) or operation not in OPERATIONS:
        return _error("unknown_operation", request_id)

    # site_id
    site_id = request["site_id"]
    if not isinstance(site_id, str) or not SITE_ID_RE.fullmatch(site_id):
        return _error("invalid_site_id", request_id)

    # params
    params_err = _validate_params(operation, request["params"])
    if params_err:
        return _error(params_err, request_id)

    # Résolution serveur (principal jamais issu du JSON)
    try:
        context = resolve_site(site_id, principal)
    except PermissionError:
        return _error("site_resolution_failed", request_id)
    except Exception:
        return _error("site_resolution_failed", request_id)

    # Aucun handler métier pour l'instant
    return {
        "success": False,
        "error": "not_implemented",
        "request_id": request_id,
    }


def main() -> None:
    try:
        raw = sys.stdin.buffer.read(MAX_PAYLOAD_BYTES + 1)
        if len(raw) > MAX_PAYLOAD_BYTES:
            print(json.dumps(_error("payload_too_large")))
            sys.exit(1)
        request = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        print(json.dumps(_error("invalid_json")))
        sys.exit(1)

    # principal doit être injecté par le wrapper SSH, jamais depuis stdin
    principal = None  # à fournir par le forced-command wrapper
    response = handle(request, principal)
    print(json.dumps(response, ensure_ascii=False))
    sys.exit(0 if response.get("success") else 1)


if __name__ == "__main__":
    main()
