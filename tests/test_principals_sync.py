"""Sync registre Principal depuis ISPConfig (fail-closed si source vide)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

from youpii.principals_sync import (
    SyncError,
    build_registry,
    build_registry_from_domains,
    fetch_web_domains,
    load_env_file,
    write_registry,
)
from youpii.provision import ISPConfig


def test_build_registry_from_domains_maps_system_user():
    domains = [
        {"domain_id": 12, "type": "vhost", "active": "y", "system_user": "web12"},
        {"domain_id": 7, "type": "vhost", "active": "y", "system_user": "web7"},
        {"domain_id": 99, "type": "alias", "active": "y", "system_user": "web99"},
        {"domain_id": 3, "type": "vhost", "active": "n", "system_user": "web3"},
    ]
    reg = build_registry_from_domains("youpii-docker", domains)
    entry = reg["youpii-docker"]
    assert entry["tenant_id"] == "youpii-docker"
    assert entry["allowed_sites"] == ["7", "12"]
    assert entry["unix_map"] == {"7": "web7", "12": "web12"}
    assert entry["ssh_key_fp"] == "youpii-docker"


def test_build_registry_refuses_empty_domains():
    with pytest.raises(SyncError, match="no usable web domains"):
        build_registry_from_domains("youpii-docker", [])


def test_build_registry_refuses_missing_key_id():
    with pytest.raises(SyncError, match="YOUPII_SSH_KEY_ID"):
        build_registry({"YOUPII_ISPC_URL": "https://x", "YOUPII_ISPC_USER": "u", "YOUPII_ISPC_PASSWORD": "p"})


def test_build_registry_refuses_missing_ispc_creds():
    with pytest.raises(SyncError, match="YOUPII_ISPC"):
        build_registry({"YOUPII_SSH_KEY_ID": "youpii-docker"})


def test_fetch_and_build_via_fake_ispc():
    calls: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.query.decode()
        body = json.loads(request.content)
        calls.append((method, body))
        ok = lambda r: httpx.Response(200, json={"code": "ok", "message": "", "response": r})
        if method == "login":
            return ok("sess")
        if method == "sites_web_domain_get":
            assert body["primary_id"] == -1
            return ok([
                {"domain_id": 5, "type": "vhost", "active": "y", "system_user": "web5"},
            ])
        if method == "logout":
            return ok(True)
        raise AssertionError(method)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ispc = ISPConfig("https://vps.test/remote/json.php", "youpii", "secret", http=http)
    domains = fetch_web_domains(ispc)
    reg = build_registry_from_domains("k1", domains, ssh_key_fp="SHA256:abc")
    assert reg["k1"]["allowed_sites"] == ["5"]
    assert reg["k1"]["unix_map"]["5"] == "web5"
    assert reg["k1"]["ssh_key_fp"] == "SHA256:abc"


def test_build_registry_with_factory_empty_source():
    class Empty:
        def __init__(self, *a, **k):
            pass

        def call(self, method, **params):
            if method == "login":
                return "s"
            if method == "sites_web_domain_get":
                return []
            if method == "logout":
                return True
            raise AssertionError(method)

        def logout(self):
            pass

    with pytest.raises(SyncError, match="empty"):
        build_registry(
            {
                "YOUPII_SSH_KEY_ID": "youpii-docker",
                "YOUPII_ISPC_URL": "https://x/remote/json.php",
                "YOUPII_ISPC_USER": "u",
                "YOUPII_ISPC_PASSWORD": "p",
            },
            ispc_factory=Empty,
        )


def test_write_registry_atomic(tmp_path, monkeypatch):
    out = tmp_path / "principals.json"
    tmp = tmp_path / "principals.json.tmp"
    reg = build_registry_from_domains(
        "youpii-docker",
        [{"domain_id": 1, "type": "vhost", "active": "y", "system_user": "web1"}],
    )
    write_registry(reg, output=out, tmp=tmp)
    assert out.exists()
    assert (out.stat().st_mode & 0o777) == 0o600
    data = json.loads(out.read_text(encoding="utf-8"))
    assert "youpii-docker" in data


def test_write_registry_refuses_empty(tmp_path):
    with pytest.raises(SyncError, match="empty"):
        write_registry({}, output=tmp_path / "p.json", tmp=tmp_path / "p.tmp")


def test_load_env_file(tmp_path):
    path = tmp_path / "youpii.env"
    path.write_text("# c\nYOUPII_SSH_KEY_ID=youpii-docker\nYOUPII_ISPC_URL='https://x'\n", encoding="utf-8")
    env = load_env_file(path)
    assert env["YOUPII_SSH_KEY_ID"] == "youpii-docker"
    assert env["YOUPII_ISPC_URL"] == "https://x"


def test_merge_empty_youpii_from_file_filled_by_coffre(tmp_path, monkeypatch):
    """YOUPII_ISPC_USER= vide dans le fichier ne doit pas masquer le coffre."""
    from youpii.principals_sync import _merge_runtime_env

    monkeypatch.setenv("YOUPII_SECRETS_DIR", str(tmp_path))
    monkeypatch.delenv("YOUPII_ISPC_USER", raising=False)
    monkeypatch.delenv("YOUPII_ISPC_PASSWORD", raising=False)
    (tmp_path / "YOUPII_ISPC_USER").write_text("youpi\n")
    (tmp_path / "YOUPII_ISPC_PASSWORD").write_text("secret\n")
    file_env = {
        "YOUPII_SSH_KEY_ID": "youpii-docker",
        "YOUPII_ISPC_URL": "https://x",
        "YOUPII_ISPC_USER": "",
        "YOUPII_ISPC_PASSWORD": "",
    }
    merged = _merge_runtime_env(file_env)
    assert merged["YOUPII_ISPC_USER"] == "youpi"
    assert merged["YOUPII_ISPC_PASSWORD"] == "secret"
    assert merged["YOUPII_SSH_KEY_ID"] == "youpii-docker"
