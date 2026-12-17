"""Revue de sécurité : adresses fournies par le client, entrées du chat."""

import socket

import httpx
import pytest

from youpii import reference


def fake_dns(monkeypatch, table):
    def getaddrinfo(host, port, *a, **k):
        if host not in table:
            raise socket.gaierror("inconnu")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], port))]
    monkeypatch.setattr(reference.socket, "getaddrinfo", getaddrinfo)


@pytest.mark.parametrize("url,ok", [
    ("https://beau-site.com/", True),
    ("http://127.0.0.1:8000/", False),
    ("http://localhost/", False),
    ("http://interne.test/", False),          # nom qui pointe vers le réseau privé
    ("http://169.254.169.254/latest/", False),
    ("https://beau-site.com:8080/", False),   # ports d'administration (ISPConfig...)
    ("file:///etc/passwd", False),
])
def test_reference_site_must_be_public(monkeypatch, url, ok):
    fake_dns(monkeypatch, {"beau-site.com": "93.184.216.34", "interne.test": "10.0.0.5",
                           "localhost": "127.0.0.1", "127.0.0.1": "127.0.0.1", "169.254.169.254": "169.254.169.254"})
    assert reference.is_public_url(url) is ok


def test_redirect_to_internal_address_is_refused(monkeypatch):
    fake_dns(monkeypatch, {"beau-site.com": "93.184.216.34", "localhost": "127.0.0.1"})
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://localhost:8080/admin"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(reference, "screenshots", lambda url: [])
    assert reference.fetch("https://beau-site.com/", http=http) is None
    assert seen == ["https://beau-site.com/"]  # la page interne n'est jamais demandée


def test_big_pages_are_cut(monkeypatch):
    fake_dns(monkeypatch, {"beau-site.com": "93.184.216.34"})
    http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=b"<html>" + b"a" * (reference.MAX_BYTES * 3))))
    assert len(reference._get(http, "https://beau-site.com/").content) == reference.MAX_BYTES


def test_block_attributes_cannot_break_out_of_comment():
    from youpii.render import _attrs

    out = _attrs({"alt": "--><script>alert(1)</script>"})
    assert "<" not in out and ">" not in out and "-->" not in out


def test_preview_cannot_run_scripts(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from youpii import config
    from youpii.web.app import create_app

    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    client = TestClient(create_app())
    r = client.get("/apercu/inconnu/accueil")
    assert "script-src 'none'" in r.headers["content-security-policy"]
    assert client.get("/").headers["x-content-type-options"] == "nosniff"
