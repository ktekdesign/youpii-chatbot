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
    req = _valid_base()
    result = handle(req, principal={"tenant_id": "tenant-a"})
    assert result["error"] == "unauthenticated"


def test_inter_tenant_access_blocked():
    req = _valid_base()
    req["site_id"] = "site-of-tenant-b"
    principal = _principal(tenant="tenant-a", sites={"site-abc123"})
    result = handle(req, principal=principal)
    assert result["error"] == "site_resolution_failed"


def test_valid_principal_still_blocked_without_resolve_gate(tmp_path, monkeypatch):
    """Gate OFF : même Principal autorisé → site_resolution_failed."""
    monkeypatch.setattr(
        "youpii.ssh_dispatcher.RESOLVE_SITE_GATE_PATH",
        tmp_path / "absent-allow-resolve-site",
    )
    req = _valid_base()
    result = handle(req, principal=_principal())
    assert result["error"] == "site_resolution_failed"


def test_unknown_field_rejected():
    req = _valid_base()
    req["extra"] = "evil"
    result = handle(req, principal=_principal())
    assert result["error"] == "invalid_schema"


def test_version_must_be_strict_int():
    req = _valid_base()
    req["version"] = True
    result = handle(req, principal=_principal())
    assert result["error"] == "unsupported_version"


def test_non_canonical_uuid_rejected():
    req = _valid_base()
    req["request_id"] = str(uuid.uuid4()).upper()
    result = handle(req, principal=_principal())
    assert result["error"] == "invalid_request_id"


def test_unknown_param_rejected():
    req = _valid_base()
    req["params"] = {"path": "../../etc/passwd"}
    result = handle(req, principal=_principal())
    assert result["error"] == "unknown_param"


def test_duplicate_keys_rejected_by_parser():
    raw = b'{"version": 1, "version": 1, "request_id": "' + str(uuid.uuid4()).encode() + b'", "operation": "site.inspect", "site_id": "s1", "params": {}}'
    with pytest.raises(ValueError):
        parse_request(raw)


def test_no_error_detail_leakage():
    req = _valid_base()
    result = handle(req, principal=_principal())
    assert "detail" not in result
    assert "PermissionError" not in json.dumps(result)
