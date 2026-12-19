"""Tests adversariaux du socle de validation du dispatcher SSH."""

from __future__ import annotations

import json
import uuid

import pytest

from youpii.ssh_dispatcher import handle, parse_request, PROTOCOL_VERSION


def _valid_base() -> dict:
    return {
        "version": PROTOCOL_VERSION,
        "request_id": str(uuid.uuid4()),
        "operation": "site.inspect",
        "site_id": "site-abc123",
        "params": {},
    }


def test_missing_principal_rejected():
    req = _valid_base()
    result = handle(req, principal=None)
    assert result["error"] == "unauthenticated"


def test_valid_schema_with_principal_still_blocked():
    req = _valid_base()
    result = handle(req, principal={"tenant_id": "tenant-a"})
    # Registre serveur non disponible → échec
    assert result["success"] is False
    assert result["error"] == "site_resolution_failed"


def test_unknown_field_rejected():
    req = _valid_base()
    req["extra"] = "evil"
    result = handle(req, principal={})
    assert result["error"] == "invalid_schema"


def test_version_must_be_strict_int():
    for bad in ["1", 1.0, True, None]:
        req = _valid_base()
        req["version"] = bad
        result = handle(req, principal={})
        assert result["error"] == "unsupported_version"


def test_non_canonical_uuid_rejected():
    req = _valid_base()
    req["request_id"] = str(uuid.uuid4()).upper()  # non canonique
    result = handle(req, principal={})
    assert result["error"] == "invalid_request_id"


def test_invalid_site_id():
    for bad in ["", "../etc", "site with space", "a" * 100]:
        req = _valid_base()
        req["site_id"] = bad
        result = handle(req, principal={})
        assert result["error"] == "invalid_site_id"


def test_unknown_param_rejected():
    req = _valid_base()
    req["params"] = {"path": "../../etc/passwd", "unix_user": "root"}
    result = handle(req, principal={})
    assert result["error"] == "unknown_param"


def test_duplicate_keys_rejected_by_parser():
    raw = b'{"version": 1, "version": 1, "request_id": "' + str(uuid.uuid4()).encode() + b'", "operation": "site.inspect", "site_id": "s1", "params": {}}'
    with pytest.raises(ValueError):
        parse_request(raw)


def test_excessive_depth_rejected():
    nested = {}
    current = nested
    for _ in range(20):
        current["a"] = {}
        current = current["a"]
    raw = json.dumps({
        "version": 1,
        "request_id": str(uuid.uuid4()),
        "operation": "site.inspect",
        "site_id": "s1",
        "params": nested,
    }).encode()
    with pytest.raises(ValueError):
        parse_request(raw)


def test_inter_tenant_attempt_blocked():
    """Même avec un principal, un site_id d'un autre tenant est refusé
    tant que le registre serveur n'existe pas."""
    req = _valid_base()
    req["site_id"] = "site-of-tenant-b"
    result = handle(req, principal={"tenant_id": "tenant-a"})
    assert result["error"] == "site_resolution_failed"


def test_no_error_detail_leakage():
    req = _valid_base()
    result = handle(req, principal={})
    assert "detail" not in result
    assert "PermissionError" not in json.dumps(result)
