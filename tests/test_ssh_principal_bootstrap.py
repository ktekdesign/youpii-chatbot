"""Bootstrap Principal depuis principals.json (wrapper --key-id)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from youpii.ssh_dispatcher import Principal, resolve_site
from youpii.ssh_principal_bootstrap import (
    load_entry,
    principal_from_entry,
    write_from_key_id,
)
from youpii import principal_transport


def _registry(tmp_path, key_id="youpii-docker", **entry_overrides):
    entry = {
        "tenant_id": key_id,
        "allowed_sites": ["12", "7"],
        "unix_map": {"12": "web12", "7": "web7"},
        "ssh_key_fp": key_id,
    }
    entry.update(entry_overrides)
    path = tmp_path / "principals.json"
    path.write_text(json.dumps({key_id: entry}), encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def _root_stat(path: Path, monkeypatch):
    """Fait passer le contrôle root-owned 0600 sans être root."""
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    original = Path.stat
    target = os.path.realpath(path)

    def fake_stat(self, *args, **kwargs):
        if os.path.realpath(str(self)) == target:
            return SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o600)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", fake_stat)


def test_principal_from_entry_ignores_unix_map():
    entry = {
        "tenant_id": "youpii-docker",
        "allowed_sites": ["12"],
        "unix_map": {"12": "web12"},
        "ssh_key_fp": "SHA256:x",
    }
    p = principal_from_entry("youpii-docker", entry)
    assert isinstance(p, Principal)
    assert p.allowed_site_ids == frozenset({"12"})
    assert not hasattr(p, "unix_map")


def test_load_entry_unknown_key(tmp_path, monkeypatch):
    path = _registry(tmp_path)
    _root_stat(path, monkeypatch)
    with pytest.raises(KeyError, match="unknown key-id"):
        load_entry("other", path)


def test_load_entry_ok(tmp_path, monkeypatch):
    path = _registry(tmp_path)
    _root_stat(path, monkeypatch)
    entry = load_entry("youpii-docker", path)
    assert entry["allowed_sites"] == ["12", "7"]
    assert entry["unix_map"]["12"] == "web12"


def test_write_from_key_id(tmp_path, monkeypatch):
    path = _registry(tmp_path)
    _root_stat(path, monkeypatch)

    parent = tmp_path / "youpii"
    principals = parent / "principals"
    parent.mkdir()
    principals.mkdir()
    os.chmod(parent, 0o700)
    os.chmod(principals, 0o700)
    monkeypatch.setattr(principal_transport, "PRINCIPAL_DIR", str(principals))
    monkeypatch.setattr(principal_transport, "_verify_dir_fd", lambda fd: True)

    sid = "a" * 24
    assert write_from_key_id("youpii-docker", sid, registry_path=path) is True
    # Fichier session écrit (lecture one-shot exige st_uid==0 : hors portée hors-root).
    session_file = principals / f"{sid}.json"
    assert session_file.is_file()
    payload = json.loads(session_file.read_text(encoding="utf-8"))
    assert payload["tenant_id"] == "youpii-docker"
    assert set(payload["allowed_sites"]) == {"12", "7"}
    assert "unix_map" not in payload  # transport Principal n'embarque pas unix_map


def test_resolve_site_still_fail_closed_despite_unix_map():
    """unix_map in JSON must not unlock resolve_site."""
    p = Principal(
        ssh_key_fingerprint="SHA256:t",
        tenant_id="youpii-docker",
        allowed_site_ids=frozenset({"12"}),
    )
    with pytest.raises(PermissionError, match="server-side site registry not available"):
        resolve_site("12", p)
