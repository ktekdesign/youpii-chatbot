"""Tests adversariaux du transport de Principal."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from youpii.principal_transport import generate_session_id, read_principal_once, write_principal_for_session
from youpii.ssh_dispatcher import Principal


def _p():
    return Principal(
        ssh_key_fingerprint="SHA256:abc",
        tenant_id="tenant-a",
        allowed_site_ids=frozenset({"site-abc123"}),
    )


def test_generate_session_id_is_unpredictable():
    a = generate_session_id()
    b = generate_session_id()
    assert a != b
    assert len(a) >= 16


def test_read_rejects_short_session_id():
    assert read_principal_once("short") is None


def test_read_rejects_path_traversal():
    assert read_principal_once("../../../etc/passwd") is None


def test_write_requires_root(tmp_path, monkeypatch):
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(tmp_path / "principals"))
    monkeypatch.setattr("os.geteuid", lambda: 1000)
    assert not write_principal_for_session(generate_session_id(), _p())


def test_dir_rejects_special_bits(tmp_path, monkeypatch):
    parent = tmp_path / "youpii"
    parent.mkdir()
    principals = parent / "principals"
    principals.mkdir()
    os.chmod(parent, 0o700)
    os.chmod(principals, 0o700 | stat.S_ISUID)
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(principals))
    monkeypatch.setattr("os.geteuid", lambda: 0)
    assert not write_principal_for_session(generate_session_id(), _p())


def test_permission_failure_returns_none(tmp_path, monkeypatch):
    principals = tmp_path / "principals"
    principals.mkdir()
    os.chmod(principals, 0o700)
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(principals))
    monkeypatch.setattr("os.geteuid", lambda: 0)
    assert read_principal_once(generate_session_id()) is None


def test_rejects_invalid_json(tmp_path, monkeypatch):
    principals = tmp_path / "principals"
    principals.mkdir()
    os.chmod(principals, 0o700)
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(principals))
    monkeypatch.setattr("os.geteuid", lambda: 0)
    sid = generate_session_id()
    path = principals / f"{sid}.json"
    path.write_text("not json")
    os.chmod(path, 0o600)
    assert read_principal_once(sid) is None


def test_rejects_empty_payload(tmp_path, monkeypatch):
    principals = tmp_path / "principals"
    principals.mkdir()
    os.chmod(principals, 0o700)
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(principals))
    monkeypatch.setattr("os.geteuid", lambda: 0)
    sid = generate_session_id()
    path = principals / f"{sid}.json"
    path.write_text("")
    os.chmod(path, 0o600)
    assert read_principal_once(sid) is None


def test_rejects_symlink(tmp_path, monkeypatch):
    principals = tmp_path / "principals"
    principals.mkdir()
    os.chmod(principals, 0o700)
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(principals))
    monkeypatch.setattr("os.geteuid", lambda: 0)
    sid = generate_session_id()
    target = principals / "real.json"
    target.write_text("{}")
    link = principals / f"{sid}.json"
    link.symlink_to(target)
    assert read_principal_once(sid) is None


def test_rejects_wrong_mode(tmp_path, monkeypatch):
    principals = tmp_path / "principals"
    principals.mkdir()
    os.chmod(principals, 0o700)
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(principals))
    monkeypatch.setattr("os.geteuid", lambda: 0)
    sid = generate_session_id()
    path = principals / f"{sid}.json"
    path.write_text(json.dumps({"ssh_key_fp": "SHA256:abc", "tenant_id": "t", "allowed_sites": ["s"]}))
    os.chmod(path, 0o644)
    assert read_principal_once(sid) is None


def test_rejects_non_dict(tmp_path, monkeypatch):
    principals = tmp_path / "principals"
    principals.mkdir()
    os.chmod(principals, 0o700)
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(principals))
    monkeypatch.setattr("os.geteuid", lambda: 0)
    sid = generate_session_id()
    path = principals / f"{sid}.json"
    path.write_text("[1, 2, 3]")
    os.chmod(path, 0o600)
    assert read_principal_once(sid) is None
