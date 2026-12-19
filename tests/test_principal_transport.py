"""Tests adversariaux du transport de Principal (dirfd)."""

from __future__ import annotations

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
    assert not any(c in a for c in "/\\.")


def test_read_rejects_short_session_id():
    assert read_principal_once("short") is None


def test_read_rejects_path_traversal():
    assert read_principal_once("../../../etc/passwd") is None


def test_write_requires_root_dir(tmp_path, monkeypatch):
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(tmp_path))
    monkeypatch.setattr("os.geteuid", lambda: 1000)  # non-root
    assert not write_principal_for_session(generate_session_id(), _p())


def test_dir_must_be_0700_root(tmp_path, monkeypatch):
    monkeypatch.setattr("youpii.principal_transport.PRINCIPAL_DIR", str(tmp_path))
    monkeypatch.setattr("os.geteuid", lambda: 0)
    os.chmod(tmp_path, 0o755)  # trop permissif
    assert not write_principal_for_session(generate_session_id(), _p())
