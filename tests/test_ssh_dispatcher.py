"""Tests adversariaux du socle de validation du dispatcher SSH."""

from __future__ import annotations

import json
import uuid

import pytest

from youpii.ssh_dispatcher import Principal, handle, parse_request, PROTOCOL_VERSION


def _valid_base() -> dict:
    return {
        "version": PROTOCOL_VERSION,
        "request_id": str(uuid.uuid4()),
        "operation": "site.inspect",
        "site_id": "site-abc123",
        "params": {},
    }


def _principal(tenant: str = "tenant-a", sites: set[str] | None = None) -> Principal:
    return Principal(
        ssh_key_fingerprint="SHA256:test",
        tenant_id=tenant,
        allowed_site_ids=frozenset(sites or {"site-abc123"}),
    )


def test_missing_principal_rejected():
    req = _valid_base()
    result = handle(req, principal=None)
    assert result["error"] == "unauthenticated"


def test_dict_principal_rejected():
    """Un dict client ne peut pas être accepté comme principal."""
    req = _valid_base()
    result = handle(req, principal={"tenant_id": "tenant-a", "allowed_site_ids": ["site-abc123"]})
    assert result["error"] == "unauthenticated"


def test_valid_principal_still_blocked_by_missing_registry():
    req = _valid_base()
    result = handle(req, principal=_principal())
    assert result["success"] is False
    assert result["error"] == "site_resolution_failed"


def test_unknown_field_rejected():
    req = _valid_base()
    req["extra"] = "evil"
    result = handle(req, principal=_principal())
    assert result["error"] == "invalid_schema"


def test_version_must_be_strict_int():
    for bad in ["1", 1.0, True, None]:
        req = _valid_base()
        req["version"] = bad
        result = handle(req, principal=_principal())
        assert result["error"] == "unsupported_version"


def test_non_canonical_uuid_rejected():
    req = _valid_base()
    req["request_id"] = str(uuid.uuid4()).upper()
    result = handle(req, principal=_principal())
    assert result["error"] == "invalid_request_id"


def test_invalid_site_id():
    for bad in ["", "../etc", "site with space", "a" * 100]:
        req = _valid_base()
        req["site_id"] = bad
        result = handle(req, principal=_principal())
        assert result["error"] == "invalid_site_id"


def test_unknown_param_rejected():
    req = _valid_base()
    req["params"] = {"path": "../../etc/passwd", "unix_user": "root"}
    result = handle(req, principal=_principal())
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


def test_inter_tenant_access_blocked():
    """Un principal du tenant A ne peut pas accéder à un site du tenant B."""
    req = _valid_base()
    req["site_id"] = "site-of-tenant-b"
    principal = _principal(tenant="tenant-a", sites={"site-abc123"})
    result = handle(req, principal=principal)
    assert result["error"] == "site_resolution_failed"


def test_principal_cannot_be_injected_via_json():
    """Même si le JSON contient un champ principal, il est ignoré."""
    req = _valid_base()
    req["principal"] = {"tenant_id": "attacker"}  # sera rejeté par le schéma
    result = handle(req, principal=_principal())
    assert result["error"] == "invalid_schema"


def test_no_error_detail_leakage():
    req = _valid_base()
    result = handle(req, principal=_principal())
    assert "detail" not in result
    assert "PermissionError" not in json.dumps(result)
