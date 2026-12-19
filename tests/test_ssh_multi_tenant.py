"""Tests adversariaux multi-tenant du dispatcher SSH.

Prouve qu'un Principal du tenant A ne peut pas accéder aux sites du tenant B,
et que resolve_site reste fail-closed même si unix_map est présent dans le registre.
"""

from __future__ import annotations

import pytest

from youpii.ssh_dispatcher import Principal, resolve_site, handle


def _principal_a() -> Principal:
    return Principal(
        ssh_key_fingerprint="SHA256:tenantA",
        tenant_id="tenant-a",
        allowed_site_ids=frozenset({"site-a1", "site-a2"}),
    )


def _principal_b() -> Principal:
    return Principal(
        ssh_key_fingerprint="SHA256:tenantB",
        tenant_id="tenant-b",
        allowed_site_ids=frozenset({"site-b1"}),
    )


def test_principal_a_cannot_access_tenant_b_site():
    pa = _principal_a()
    assert not pa.can_access("site-b1")
    with pytest.raises(PermissionError):
        resolve_site("site-b1", pa)


def test_principal_b_cannot_access_tenant_a_site():
    pb = _principal_b()
    assert not pb.can_access("site-a1")
    with pytest.raises(PermissionError):
        resolve_site("site-a1", pb)


def test_resolve_site_fail_closed_even_for_authorized_site():
    """Même pour un site autorisé dans allowed_sites, resolve_site refuse
    tant que le registre site→Unix n'est pas explicitement consommé."""
    pa = _principal_a()
    with pytest.raises(PermissionError, match="server-side site registry not available"):
        resolve_site("site-a1", pa)


def test_handle_rejects_cross_tenant_request():
    pa = _principal_a()
    request = {
        "version": 1,
        "request_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "operation": "site.inspect",
        "site_id": "site-b1",
        "params": {},
    }
    resp = handle(request, pa)
    assert resp["success"] is False
    assert resp["error"] == "site_resolution_failed"


def test_handle_unauthenticated_when_no_principal():
    request = {
        "version": 1,
        "request_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "operation": "site.inspect",
        "site_id": "site-a1",
        "params": {},
    }
    resp = handle(request, None)
    assert resp["success"] is False
    assert resp["error"] == "unauthenticated"
