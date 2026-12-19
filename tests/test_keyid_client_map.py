"""Autorité Option 2 : /etc/youpii/keyid-client.map (fail-closed, isolation A/B)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from youpii.keyid_client_map import (
    KeyidClientMapError,
    load_keyid_client_map,
    upsert_keyid_client_map,
)
from youpii.principals_sync import (
    SyncError,
    build_isolated_registry,
    build_registry_isolated,
)


# API rows sans client_id (live VPS) — ownership via fixture jointure MySQL.
_ADVERSARIAL_DOMAINS = [
    {"domain_id": 10, "type": "vhost", "active": "y", "system_user": "web10"},
    {"domain_id": 11, "type": "vhost", "active": "y", "system_user": "web11"},
    {"domain_id": 20, "type": "vhost", "active": "y", "system_user": "web20"},
    {"domain_id": 21, "type": "alias", "active": "y", "system_user": "web21"},
]

_ADVERSARIAL_DB = {
    7: {10, 11},
    9: {20, 21},
}


def _db_ids(client_id: int) -> set[int]:
    return set(_ADVERSARIAL_DB.get(client_id, set()))


def test_load_fails_closed_when_absent(tmp_path):
    missing = tmp_path / "keyid-client.map"
    with pytest.raises(KeyidClientMapError, match="missing"):
        load_keyid_client_map(missing)


def test_load_fails_closed_when_empty(tmp_path):
    path = tmp_path / "keyid-client.map"
    path.write_text("", encoding="utf-8")
    with pytest.raises(KeyidClientMapError, match="empty"):
        load_keyid_client_map(path)


def test_load_fails_closed_when_corrupt(tmp_path):
    path = tmp_path / "keyid-client.map"
    path.write_text("not-a-valid-line\n", encoding="utf-8")
    with pytest.raises(KeyidClientMapError, match="corrupt"):
        load_keyid_client_map(path)

    path.write_text("key-a:0\n", encoding="utf-8")
    with pytest.raises(KeyidClientMapError, match="corrupt"):
        load_keyid_client_map(path)

    path.write_text("bad key:7\n", encoding="utf-8")
    with pytest.raises(KeyidClientMapError, match="corrupt"):
        load_keyid_client_map(path)

    path.write_text("key-a:7\nkey-a:9\n", encoding="utf-8")
    with pytest.raises(KeyidClientMapError, match="duplicate"):
        load_keyid_client_map(path)


def test_upsert_atomic_and_mode(tmp_path):
    path = tmp_path / "keyid-client.map"
    upsert_keyid_client_map("key-a", 7, path=path, require_root=False)
    assert path.is_file()
    if hasattr(os, "chmod") and os.name == "posix":
        assert (path.stat().st_mode & 0o777) == 0o600
    assert load_keyid_client_map(path) == {"key-a": 7}

    upsert_keyid_client_map("key-b", 9, path=path, require_root=False)
    # Idempotent : même client_id accepté ; réassignation refusée (test dédié).
    upsert_keyid_client_map("key-a", 7, path=path, require_root=False)
    assert load_keyid_client_map(path) == {"key-a": 7, "key-b": 9}
    assert path.read_text(encoding="utf-8") == "key-a:7\nkey-b:9\n"


def test_upsert_fails_closed_without_root_on_default_semantics(tmp_path, monkeypatch):
    path = tmp_path / "keyid-client.map"
    geteuid = getattr(os, "geteuid", None)
    if geteuid is None:
        pytest.skip("geteuid unavailable on this platform")
    if geteuid() == 0:
        pytest.skip("running as root")
    with pytest.raises(KeyidClientMapError, match="requires root"):
        upsert_keyid_client_map("key-a", 7, path=path, require_root=True)


def test_upsert_refuses_keyid_client_reassignment(tmp_path):
    """key-id déjà lié : changement de client_id → refuse (fail-closed)."""
    path = tmp_path / "keyid-client.map"
    upsert_keyid_client_map("key-a", 7, path=path, require_root=False)
    with pytest.raises(KeyidClientMapError, match="refusing reassignment"):
        upsert_keyid_client_map("key-a", 9, path=path, require_root=False)
    # Map inchangée après refus.
    assert load_keyid_client_map(path) == {"key-a": 7}


def test_map_concurrent_upserts_remain_consistent(tmp_path):
    """Deux upserts parallèles (clés distinctes) → map finale cohérente (lock)."""
    import threading

    path = tmp_path / "keyid-client.map"
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def writer(key_id: str, client_id: int) -> None:
        try:
            barrier.wait(timeout=5)
            upsert_keyid_client_map(key_id, client_id, path=path, require_root=False)
        except BaseException as err:  # noqa: BLE001 — collect for assert
            errors.append(err)

    t1 = threading.Thread(target=writer, args=("key-a", 7))
    t2 = threading.Thread(target=writer, args=("key-b", 9))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)
    assert not errors, f"concurrent upsert failed: {errors!r}"
    assert load_keyid_client_map(path) == {"key-a": 7, "key-b": 9}


def test_adversarial_isolation_from_map_file(tmp_path):
    """A/B : key-a↔client 7, key-b↔client 9 — aucun site croisé (map + jointure DB)."""
    path = tmp_path / "keyid-client.map"
    upsert_keyid_client_map("key-a", 7, path=path, require_root=False)
    upsert_keyid_client_map("key-b", 9, path=path, require_root=False)
    mapping = load_keyid_client_map(path)
    reg = build_isolated_registry(
        mapping,
        _ADVERSARIAL_DOMAINS,
        domain_ids_for_client=_db_ids,
    )

    assert set(reg) == {"key-a", "key-b"}
    assert reg["key-a"]["allowed_sites"] == ["10", "11"]
    assert reg["key-b"]["allowed_sites"] == ["20"]
    assert "20" not in reg["key-a"]["allowed_sites"]
    assert "10" not in reg["key-b"]["allowed_sites"]
    assert "11" not in reg["key-b"]["allowed_sites"]


def test_build_registry_isolated_fails_closed_absent_map(tmp_path):
    missing = tmp_path / "absent.map"
    with pytest.raises(SyncError, match="missing"):
        build_registry_isolated(
            {
                "YOUPII_ISPC_URL": "https://x",
                "YOUPII_ISPC_USER": "u",
                "YOUPII_ISPC_PASSWORD": "p",
            },
            map_path=missing,
            domain_ids_for_client=_db_ids,
        )


def test_build_registry_isolated_fails_closed_corrupt_map(tmp_path):
    path = tmp_path / "keyid-client.map"
    path.write_text("@@@\n", encoding="utf-8")
    with pytest.raises(SyncError, match="corrupt"):
        build_registry_isolated(
            {
                "YOUPII_ISPC_URL": "https://x",
                "YOUPII_ISPC_USER": "u",
                "YOUPII_ISPC_PASSWORD": "p",
            },
            map_path=path,
            domain_ids_for_client=_db_ids,
        )


def test_build_registry_isolated_filters_by_map_and_db(tmp_path):
    path = tmp_path / "keyid-client.map"
    path.write_text("key-a:7\nkey-b:9\n", encoding="utf-8")

    class Fake:
        def __init__(self, *a, **k):
            pass

        def call(self, method, **params):
            if method == "login":
                return "s"
            if method == "sites_web_domain_get":
                return list(_ADVERSARIAL_DOMAINS)
            if method == "logout":
                return True
            raise AssertionError(method)

        def logout(self):
            pass

    reg = build_registry_isolated(
        {
            "YOUPII_ISPC_URL": "https://x/remote/json.php",
            "YOUPII_ISPC_USER": "u",
            "YOUPII_ISPC_PASSWORD": "p",
        },
        ispc_factory=Fake,
        map_path=path,
        domain_ids_for_client=_db_ids,
    )
    assert set(reg) == {"key-a", "key-b"}
    assert reg["key-a"]["allowed_sites"] == ["10", "11"]
    assert reg["key-b"]["allowed_sites"] == ["20"]


def test_build_registry_isolated_fails_closed_without_db_password(tmp_path):
    """Sans injectable DB : exige YOUPII_PRINCIPALS_DB_PASSWORD (fail-closed)."""
    path = tmp_path / "keyid-client.map"
    path.write_text("key-a:7\n", encoding="utf-8")

    class Fake:
        def __init__(self, *a, **k):
            pass

        def call(self, method, **params):
            if method == "login":
                return "s"
            if method == "sites_web_domain_get":
                return list(_ADVERSARIAL_DOMAINS)
            if method == "logout":
                return True
            raise AssertionError(method)

        def logout(self):
            pass

    with pytest.raises(SyncError, match="YOUPII_PRINCIPALS_DB_PASSWORD"):
        build_registry_isolated(
            {
                "YOUPII_ISPC_URL": "https://x/remote/json.php",
                "YOUPII_ISPC_USER": "u",
                "YOUPII_ISPC_PASSWORD": "p",
            },
            ispc_factory=Fake,
            map_path=path,
        )
