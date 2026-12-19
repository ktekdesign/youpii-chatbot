"""Adversarial tests : resolve_site consomme unix_map derrière gate staging."""

from __future__ import annotations

import uuid

import pytest

from youpii.ssh_dispatcher import (
    Principal,
    handle,
    parse_unix_map,
    resolve_site,
    resolve_site_gate_enabled,
    PROTOCOL_VERSION,
)


def _principal(
    sites: set[str] | None = None,
    unix_map: set[tuple[str, str]] | frozenset[tuple[str, str]] | None = None,
    tenant: str = "key-id-test-a",
) -> Principal:
    allowed = frozenset(sites or {"2"})
    if unix_map is None:
        umap = frozenset({(sid, f"web{sid}") for sid in allowed})
    else:
        umap = frozenset(unix_map)
    return Principal(
        ssh_key_fingerprint=tenant,
        tenant_id=tenant,
        allowed_site_ids=allowed,
        unix_map=umap,
    )


def _req(site_id: str, operation: str = "site.inspect") -> dict:
    return {
        "version": PROTOCOL_VERSION,
        "request_id": str(uuid.uuid4()),
        "operation": operation,
        "site_id": site_id,
        "params": {},
    }


def _enable_gate(tmp_path, monkeypatch):
    gate = tmp_path / "allow-resolve-site"
    gate.write_text("", encoding="utf-8")
    monkeypatch.setattr("youpii.ssh_dispatcher.RESOLVE_SITE_GATE_PATH", gate)
    return gate


# --- Gate ---


def test_gate_default_off(tmp_path, monkeypatch):
    missing = tmp_path / "absent"
    monkeypatch.setattr("youpii.ssh_dispatcher.RESOLVE_SITE_GATE_PATH", missing)
    assert resolve_site_gate_enabled() is False


def test_gate_on_when_flag_present(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    assert resolve_site_gate_enabled() is True


def test_resolve_fail_closed_when_gate_off(tmp_path, monkeypatch):
    missing = tmp_path / "absent"
    monkeypatch.setattr("youpii.ssh_dispatcher.RESOLVE_SITE_GATE_PATH", missing)
    p = _principal(sites={"2"}, unix_map={("2", "web2")})
    with pytest.raises(PermissionError, match="server-side site registry not available"):
        resolve_site("2", p)


# --- Allow path ---


def test_resolve_allow_authorized_with_valid_unix_map(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    p = _principal(sites={"2"}, unix_map={("2", "web2")})
    site = resolve_site("2", p)
    assert site == {"site_id": "2", "unix_user": "web2"}


def test_site_inspect_success_after_resolve(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    p = _principal(sites={"2"}, unix_map={("2", "web2")})
    result = handle(_req("2"), principal=p)
    assert result["success"] is True
    assert result["site_id"] == "2"
    assert result["unix_user"] == "web2"
    assert "error" not in result


def test_site_prepare_success_authorized(tmp_path, monkeypatch):
    """Second business handler: authorized site succeeds behind the same gates."""
    _enable_gate(tmp_path, monkeypatch)
    p = _principal(sites={"2"}, unix_map={("2", "web2")})
    result = handle(_req("2", operation="site.prepare"), principal=p)
    assert result["success"] is True
    assert result["site_id"] == "2"
    assert result["unix_user"] == "web2"
    assert result["prepared"] is True
    assert "error" not in result


def test_site_prepare_refuses_cross_tenant(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    p = _principal(sites={"2"}, unix_map={("2", "web2")})
    result = handle(_req("3", operation="site.prepare"), principal=p)
    assert result["success"] is False
    assert result["error"] == "site_resolution_failed"


def test_site_prepare_unauthenticated(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    result = handle(_req("2", operation="site.prepare"), principal=None)
    assert result["error"] == "unauthenticated"


def test_other_ops_still_not_implemented_after_resolve(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    p = _principal(sites={"2"}, unix_map={("2", "web2")})
    result = handle(_req("2", operation="file.write"), principal=p)
    assert result["error"] == "not_implemented"


# --- Deny paths ---


def test_deny_unauthorized_site(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    p = _principal(sites={"2"}, unix_map={("2", "web2")})
    with pytest.raises(PermissionError, match="site not authorized"):
        resolve_site("3", p)
    result = handle(_req("3"), principal=p)
    assert result["error"] == "site_resolution_failed"
    prepare_cross = handle(_req("3", operation="site.prepare"), principal=p)
    assert prepare_cross["error"] == "site_resolution_failed"


def test_deny_missing_unix_map_entry(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    # Principal autorisé pour 2 mais map vide (transport legacy / corrupt).
    p = Principal(
        ssh_key_fingerprint="k",
        tenant_id="k",
        allowed_site_ids=frozenset({"2"}),
        unix_map=frozenset(),
    )
    with pytest.raises(PermissionError, match="unix_map entry missing"):
        resolve_site("2", p)


def test_deny_empty_unix_user_via_corrupt_principal(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    p = Principal(
        ssh_key_fingerprint="k",
        tenant_id="k",
        allowed_site_ids=frozenset({"2"}),
        unix_map=frozenset({("2", "")}),
    )
    with pytest.raises(PermissionError, match="invalid unix_map entry"):
        resolve_site("2", p)


def test_deny_path_traversal_unix_user(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    p = Principal(
        ssh_key_fingerprint="k",
        tenant_id="k",
        allowed_site_ids=frozenset({"2"}),
        unix_map=frozenset({("2", "../root")}),
    )
    with pytest.raises(PermissionError, match="invalid unix_map entry"):
        resolve_site("2", p)


def test_deny_invalid_principal_type(tmp_path, monkeypatch):
    _enable_gate(tmp_path, monkeypatch)
    with pytest.raises(PermissionError, match="invalid principal type"):
        resolve_site("2", {"allowed_site_ids": {"2"}})  # type: ignore[arg-type]


# --- parse_unix_map adversarial ---


def test_parse_unix_map_ok():
    assert parse_unix_map({"2": "web2", "3": "web3"}, frozenset({"2", "3"})) == frozenset(
        {("2", "web2"), ("3", "web3")}
    )


@pytest.mark.parametrize(
    "raw,allowed,match",
    [
        (None, {"2"}, "type"),
        ([], {"2"}, "type"),
        ("web2", {"2"}, "type"),
        ({}, {"2"}, "empty"),
        ({"2": "web2", "9": "web9"}, {"2"}, "not in allowed"),
        ({"2": "web2"}, {"2", "3"}, "incomplete"),
        ({2: "web2"}, {"2"}, "site_id"),  # type: ignore[dict-item]
        ({"2": 12}, {"2"}, "unix_user"),
        ({"2": ""}, {"2"}, "unix_user"),
        ({"2": "Web2"}, {"2"}, "unix_user"),  # majuscule refusée
        ({"2": "web/2"}, {"2"}, "unix_user"),
        ({"2": "../etc"}, {"2"}, "unix_user"),
        ({"2": "root;id"}, {"2"}, "unix_user"),
        ({"../../x": "web2"}, {"../../x"}, "site_id"),
    ],
)
def test_parse_unix_map_rejects(raw, allowed, match):
    with pytest.raises(ValueError, match=match):
        parse_unix_map(raw, frozenset(allowed))
