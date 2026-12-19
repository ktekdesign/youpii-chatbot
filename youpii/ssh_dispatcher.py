"""Dispatcher SSH sécurisé pour le provisioning Youpii.

Protocole JSON strict sur stdin. Aucune commande shell libre.
L'identité site ↔ utilisateur Unix est résolue côté serveur.
"""

from __future__ import annotations

import json
import sys
import uuid
from typing import Any

PROTOCOL_VERSION = 1

# Catalogue fermé des opérations
OPERATIONS = {
    "site.inspect",
    "site.prepare",
    "file.write",
    "wordpress.install",
    "wordpress.manage",
    "theme.install",
    "site.finalize",
}

# Catalogue fermé des sous-commandes WP-CLI autorisées
WP_CLI_CATALOG = {
    "core.is-installed",
    "core.download",
    "core.install",
    "config.set",
    "option.update",
    "rewrite.structure",
    "plugin.delete",
    "theme.install",
    "language.core.install",
    "site.switch-language",
    "user.create",
    "user.application-password.create",
}


def resolve_site(site_id: str) -> dict[str, Any]:
    """Résout site_id → tenant + compte Unix + chemins. À implémenter."""
    # TODO: lecture registre serveur, vérification autorisation
    raise NotImplementedError("resolve_site à implémenter avec registre serveur")


def handle(request: dict[str, Any]) -> dict[str, Any]:
    if request.get("version") != PROTOCOL_VERSION:
        return {"success": False, "error": "unsupported_version"}
    op = request.get("operation")
    if op not in OPERATIONS:
        return {"success": False, "error": "unknown_operation", "operation": op}
    # Rejet des champs inconnus
    allowed = {"version", "request_id", "operation", "site_id", "params"}
    if set(request) - allowed:
        return {"success": False, "error": "unknown_fields"}

    request_id = request.get("request_id") or str(uuid.uuid4())
    site_id = request.get("site_id")
    if not site_id:
        return {"success": False, "error": "missing_site_id", "request_id": request_id}

    try:
        context = resolve_site(site_id)
    except Exception as err:
        return {"success": False, "error": "site_resolution_failed", "request_id": request_id, "detail": str(err)}

    # TODO: dispatch vers les handlers sécurisés (shell=False, chemins serveur)
    return {
        "success": True,
        "request_id": request_id,
        "result": {"status": "not_implemented", "operation": op, "site": context.get("site_id")},
    }


def main() -> None:
    try:
        raw = sys.stdin.read()
        request = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        print(json.dumps({"success": False, "error": "invalid_json"}))
        sys.exit(1)

    response = handle(request)
    print(json.dumps(response, ensure_ascii=False))
    sys.exit(0 if response.get("success") else 1)


if __name__ == "__main__":
    main()
