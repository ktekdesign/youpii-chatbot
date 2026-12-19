"""Tests adversariaux du transport de Principal par fichier temporaire."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path

import pytest

from youpii.principal_transport import PRINCIPAL_DIR, read_principal_once, write_principal_for_session
from youpii.ssh_dispatcher import Principal


def _p(sites=None):
    return Principal(
        ssh_key_fingerprint="SHA256:abc",
        tenant_id="tenant-a",
        allowed_site_ids=frozenset(sites or {"site-abc123"}),
    )


def test_write_and_read_once(tmp_path, monkeypatch):
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", tmp_path)
    # Simule root (tests unitaires)
    monkeypatch.setattr("os.geteuid", lambda: 0)
    assert write_principal_for_session("sess1", _p())
    p = read_principal_once("sess1")
    assert p is not None
    assert p.tenant_id == "tenant-a"
    # Lecture unique : second appel échoue
    assert read_principal_once("sess1") is None


def test_exclusive_creation(tmp_path, monkeypatch):
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", tmp_path)
    monkeypatch.setattr("os.geteuid", lambda: 0)
    assert write_principal_for_session("sess2", _p())
    assert not write_principal_for_session("sess2", _p())  # collision


def test_symlink_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", tmp_path)
    monkeypatch.setattr("os.geteuid", lambda: 0)
    target = tmp_path / "real.json"
    target.write_text("{}")
    link = tmp_path / "sess3.json"
    link.symlink_to(target)
    assert read_principal_once("sess3") is None


def test_wrong_permissions_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", tmp_path)
    monkeypatch.setattr("os.geteuid", lambda: 0)
    path = tmp_path / "sess4.json"
    path.write_text(json.dumps({
        "ssh_key_fp": "SHA256:abc",
        "tenant_id": "tenant-a",
        "allowed_sites": ["site-abc123"],
    }))
    os.chmod(path, 0o644)  # trop permissif
    # fstat vérifie le mode ; ici on force un mauvais mode
    assert read_principal_once("sess4") is None


def test_hostile_youpi_vars_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", tmp_path)
    os.environ["YOUPI_TENANT_ID"] = "attacker"
    os.environ["YOUPI_ALLOWED_SITES"] = "evil"
    monkeypatch.setattr("os.geteuid", lambda: 0)
    assert write_principal_for_session("sess5", _p())
    p = read_principal_once("sess5")
    assert p is not None
    assert p.tenant_id == "tenant-a"  # non influencé par l'env


def test_invalid_session_id():
    assert read_principal_once("../evil") is None
    assert read_principal_once("") is None


def test_missing_file_returns_none():
    assert read_principal_once("nonexistent-session") is None
