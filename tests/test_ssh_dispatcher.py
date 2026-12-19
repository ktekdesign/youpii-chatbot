"""Tests adversariaux du socle de validation du dispatcher SSH."""

from __future__ import annotations

import json
import os
import uuid

import pytest

from youpii.ssh_dispatcher import (
    ENV_ALLOWED_SITES,
    ENV_SSH_KEY_FP,
    ENV_TENANT_ID,
    Principal,
    _clear_client_env,
    handle,
    parse_request,
    PROTOCOL_VERSION,
)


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


def _clear_env():
    for k in (ENV_SSH_KEY_FP, ENV_TENANT_ID, ENV_ALLOWED_SITES):
        os.environ.pop(k, None)


def test_missing_principal_rejected():
    req = _valid_base()
    result = handle(req, principal=None)
    assert result["error"] == "unauthenticated"


def test_dict_principal_rejected():
    req = _valid_base()
    result = handle(req, principal={"tenant_id": "tenant-a"})
    assert result["error"] == "unauthenticated"


def test_from_wrapper_env_rejects_missing_vars():
    _clear_env()
    assert Principal.from_wrapper_env() is None


def test_from_wrapper_env_rejects_invalid_fingerprint():
    _clear_env()
    os.environ[ENV_SSH_KEY_FP] = "invalid fingerprint with spaces"
    os.environ[ENV_TENANT_ID] = "tenant-a"
    os.environ[ENV_ALLOWED_SITES] = "site-abc123"
    try:
        assert Principal.from_wrapper_env() is None
    finally:
        _clear_env()


def test_from_wrapper_env_accepts_valid():
    _clear_env()
    os.environ[ENV_SSH_KEY_FP] = "SHA256:abc123"
    os.environ[ENV_TENANT_ID] = "tenant-a"
    os.environ[ENV_ALLOWED_SITES] = "site-abc123,site-def456"
    try:
        p = Principal.from_wrapper_env()
        assert p is not None
        assert p.tenant_id == "tenant-a"
        assert "site-def456" in p.allowed_site_ids
    finally:
        _clear_env()


def test_client_cannot_override_principal_via_env_in_request():
    req = _valid_base()
    req["YOUPI_TENANT_ID"] = "attacker"
    result = handle(req, principal=_principal())
    assert result["error"] == "invalid_schema"


def test_hostile_env_does_not_create_principal():
    """Un environnement hostile (variables client) ne peut pas forger un Principal."""
    os.environ["SSH_ORIGINAL_COMMAND"] = "sudo -u web1 -- id"
    os.environ["USER"] = "attacker"
    os.environ["HOME"] = "/tmp/evil"
    _clear_env()
    assert Principal.from_wrapper_env() is None
    _clear_client_env()
    assert "SSH_ORIGINAL_COMMAND" not in os.environ


def test_inter_tenant_access_blocked():
    req = _valid_base()
    req["site_id"] = "site-of-tenant-b"
    principal = _principal(tenant="tenant-a", sites={"site-abc123"})
    result = handle(req, principal=principal)
    assert result["error"] == "site_resolution_failed"


def test_valid_principal_still_blocked_by_missing_registry():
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
