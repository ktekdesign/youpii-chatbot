"""Tests adversariaux du socle de validation du dispatcher SSH."""

from __future__ import annotations

import json
import uuid

import pytest

from youpii.ssh_dispatcher import handle, PROTOCOL_VERSION


def _valid_base() -> dict:
    return {
        "version": PROTOCOL_VERSION,
        "request_id": str(uuid.uuid4()),
        "operation": "site.inspect",
        "site_id": "site-abc123",
        "params": {},
    }


def test_valid_schema_reaches_resolution():
    req = _valid_base()
    result = handle(req)
    # resolve_site non implémenté → échec générique, pas d'exception
    assert result["success"] is False
    assert result["error"] == "site_resolution_failed"
    assert result["request_id"] == req["request_id"]


def test_unknown_field_rejected():
    req = _valid_base()
    req["extra"] = "evil"
    result = handle(req)
    assert result["success"] is False
    assert result["error"] == "invalid_schema"


def test_missing_field_rejected():
    req = _valid_base()
    del req["params"]
    result = handle(req)
    assert result["error"] == "invalid_schema"


def test_version_must_be_strict_int():
    for bad in ["1", 1.0, True, None]:
        req = _valid_base()
        req["version"] = bad
        result = handle(req)
        assert result["error"] == "unsupported_version"


def test_invalid_request_id():
    req = _valid_base()
    req["request_id"] = "not-a-uuid"
    result = handle(req)
    assert result["error"] == "invalid_request_id"


def test_invalid_site_id():
    for bad in ["", "../etc", "site with space", "a" * 100, "site/../evil"]:
        req = _valid_base()
        req["site_id"] = bad
        result = handle(req)
        assert result["error"] == "invalid_site_id"


def test_unknown_operation():
    req = _valid_base()
    req["operation"] = "shell.exec"
    result = handle(req)
    assert result["error"] == "unknown_operation"


def test_params_must_be_object():
    req = _valid_base()
    req["params"] = ["evil"]
    result = handle(req)
    assert result["error"] == "invalid_params_type"


def test_unknown_param_rejected():
    req = _valid_base()
    req["params"] = {"path": "../../etc/passwd", "unix_user": "root", "command": "id"}
    result = handle(req)
    assert result["error"] == "unknown_param"


def test_no_error_detail_leakage():
    req = _valid_base()
    result = handle(req)
    assert "detail" not in result
    assert "NotImplemented" not in json.dumps(result)
