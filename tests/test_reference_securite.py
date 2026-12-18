"""Revue de sécurité : rebinding DNS, domaine, WP-CLI, adresses réservées."""

import pytest


class _Stream:
    def __init__(self, addr):
        self.addr = addr

    def get_extra_info(self, name):
        return self.addr if name == "server_addr" else None


class _Resp:
    def __init__(self, addr):
        self.extensions = {"network_stream": _Stream(addr)}


def test_connection_to_a_private_address_is_refused_after_dns_check():
    from youpii.reference import _ip_is_public, _peer_is_public
    assert not _peer_is_public(_Resp(("127.0.0.1", 443)))
    assert not _peer_is_public(_Resp(("10.0.0.5", 80)))
    assert not _peer_is_public(_Resp(None))
    assert _peer_is_public(_Resp(("93.184.215.14", 443)))
    assert not _ip_is_public("::1") and not _ip_is_public("") and _ip_is_public("8.8.8.8")


def test_invalid_base_domain_is_an_error_not_a_silent_fallback(monkeypatch):
    from youpii.web.app import base_domain
    monkeypatch.setenv("YOUPII_DOMAINE", "pas un domaine")
    with pytest.raises(RuntimeError):
        base_domain()
    monkeypatch.setenv("YOUPII_DOMAINE", "youpihosting.com")
    assert base_domain() == "youpihosting.com"


def test_server_names_are_reserved(monkeypatch):
    from youpii.web.app import RESERVED_ADDRESSES, RESERVED_PATTERN
    for name in ("srv1", "srv12", "mx2", "ns3", "vps"):
        assert RESERVED_PATTERN.match(name)
    assert {"youpi", "autoconfig", "autodiscover", "cdn", "status"} <= RESERVED_ADDRESSES
    assert not RESERVED_PATTERN.match("srvice-plomberie")


def test_wp_cli_is_installed_only_with_the_expected_checksum(monkeypatch):
    from youpii import provision
    cmd = provision.wp_cli_install_command()
    assert "sha512sum -c" in cmd and provision.WP_CLI_SHA512 in cmd
    assert cmd.index("sha512sum") < cmd.index("install -m 755")
    monkeypatch.setattr(provision, "WP_CLI_SHA512", "abc")
    with pytest.raises(provision.ProvisionError):
        provision.wp_cli_install_command()
