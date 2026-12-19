"""Tests d'intégration adversariaux : isolation ISPConfig A/B.

Simule deux key-id distincts (tenant A et tenant B) construits depuis
des listes de domaines ISPConfig, puis prouve qu'un Principal A ne peut
pas résoudre un site B. resolve_site reste fail-closed.
"""

from __future__ import annotations

import pytest

from youpii.principals_sync import build_registry_from_domains
from youpii.ssh_dispatcher import Principal, resolve_site
from youpii.ssh_principal_bootstrap import principal_from_entry


def test_ispconfig_two_key_ids_are_isolated():
    """Deux key-id distincts produisent des allowed_sites disjoints."""
    domains_a = [
        {"domain_id": 10, "type": "vhost", "active": "y", "system_user": "web10"},
        {"domain_id": 11, "type": "vhost", "active": "y", "system_user": "web11"},
    ]
    domains_b = [
        {"domain_id": 20, "type": "vhost", "active": "y", "system_user": "web20"},
    ]

    reg_a = build_registry_from_domains("key-a", domains_a)
    reg_b = build_registry_from_domains("key-b", domains_b)

    entry_a = reg_a["key-a"]
    entry_b = reg_b["key-b"]

    assert set(entry_a["allowed_sites"]) == {"10", "11"}
    assert set(entry_b["allowed_sites"]) == {"20"}
    assert entry_a["allowed_sites"] != entry_b["allowed_sites"]

    pa = principal_from_entry("key-a", entry_a)
    pb = principal_from_entry("key-b", entry_b)

    assert pa.can_access("10")
    assert not pa.can_access("20")
    assert pb.can_access("20")
    assert not pb.can_access("10")


def test_principal_a_cannot_resolve_site_b():
    domains_a = [{"domain_id": 10, "type": "vhost", "active": "y", "system_user": "web10"}]
    domains_b = [{"domain_id": 20, "type": "vhost", "active": "y", "system_user": "web20"}]

    reg_a = build_registry_from_domains("key-a", domains_a)
    reg_b = build_registry_from_domains("key-b", domains_b)

    pa = principal_from_entry("key-a", reg_a["key-a"])
    pb = principal_from_entry("key-b", reg_b["key-b"])

    with pytest.raises(PermissionError):
        resolve_site("20", pa)
    with pytest.raises(PermissionError):
        resolve_site("10", pb)


def test_resolve_site_fail_closed_even_for_own_site():
    """Même pour un site autorisé, resolve_site refuse tant que le registre
    site→Unix n'est pas explicitement consommé."""
    domains = [{"domain_id": 10, "type": "vhost", "active": "y", "system_user": "web10"}]
    reg = build_registry_from_domains("key-a", domains)
    p = principal_from_entry("key-a", reg["key-a"])

    with pytest.raises(PermissionError, match="server-side site registry not available"):
        resolve_site("10", p)
