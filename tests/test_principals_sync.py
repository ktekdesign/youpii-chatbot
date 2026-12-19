"""Sync registre Principal depuis ISPConfig (fail-closed si source vide)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

from youpii.principals_sync import (
    SyncError,
    build_isolated_registry,
    build_registry,
    build_registry_from_domains,
    fetch_web_domains,
    filter_domains_by_domain_ids,
    load_env_file,
    mysql_fetch_domain_ids_for_client,
    require_keyid_client_map,
    write_registry,
)
from youpii.provision import ISPConfig


# Deux clients ISPConfig / deux key-ids (scénario adversarial multi-tenant).
# Rows API sans champ client_id (contrat live VPS) — ownership via jointure MySQL.
# Voir aussi tests/test_keyid_client_map.py (fichier Option 2 absent/corrupt + isolation).
_ADVERSARIAL_DOMAINS = [
    {"domain_id": 10, "type": "vhost", "active": "y", "system_user": "web10"},
    {"domain_id": 11, "type": "vhost", "active": "y", "system_user": "web11"},
    {"domain_id": 20, "type": "vhost", "active": "y", "system_user": "web20"},
    {"domain_id": 21, "type": "alias", "active": "y", "system_user": "web21"},
]

# client_id 7 → domains 10,11 ; client_id 9 → domains 20,21 (alias exclu plus bas).
_ADVERSARIAL_DB = {
    7: {10, 11},
    9: {20, 21},
}


def _db_ids(client_id: int) -> set[int]:
    return set(_ADVERSARIAL_DB.get(client_id, set()))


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
    if os.name == "posix":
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
    monkeypatch.delenv("YOUPII_PRINCIPALS_DB_PASSWORD", raising=False)
    (tmp_path / "YOUPII_ISPC_USER").write_text("youpi\n")
    (tmp_path / "YOUPII_ISPC_PASSWORD").write_text("secret\n")
    (tmp_path / "YOUPII_PRINCIPALS_DB_PASSWORD").write_text("db-pass\n")
    file_env = {
        "YOUPII_SSH_KEY_ID": "youpii-docker",
        "YOUPII_ISPC_URL": "https://x",
        "YOUPII_ISPC_USER": "",
        "YOUPII_ISPC_PASSWORD": "",
    }
    merged = _merge_runtime_env(file_env)
    assert merged["YOUPII_ISPC_USER"] == "youpi"
    assert merged["YOUPII_ISPC_PASSWORD"] == "secret"
    assert merged["YOUPII_PRINCIPALS_DB_PASSWORD"] == "db-pass"
    assert merged["YOUPII_SSH_KEY_ID"] == "youpii-docker"


def test_merge_fails_closed_on_unreadable_coffre(tmp_path, monkeypatch):
    """Coffre présent mais illisible → SyncError (pas fallback silencieux)."""
    from youpii.principals_sync import SyncError, _merge_runtime_env

    monkeypatch.setenv("YOUPII_SECRETS_DIR", str(tmp_path))
    monkeypatch.delenv("YOUPII_PRINCIPALS_DB_PASSWORD", raising=False)
    secret = tmp_path / "YOUPII_PRINCIPALS_DB_PASSWORD"
    secret.write_text("x")

    def boom(*_a, **_k):
        raise PermissionError("denied")

    monkeypatch.setattr(type(secret), "read_text", boom)
    with pytest.raises(SyncError, match="coffre unreadable"):
        _merge_runtime_env({})


# --- Isolation multi-client (Option 2 : keyid-client.map + jointure MySQL) ---


def test_require_keyid_client_map_fails_closed_when_missing():
    with pytest.raises(SyncError, match="map missing"):
        require_keyid_client_map(None)
    with pytest.raises(SyncError, match="map missing"):
        require_keyid_client_map({})


def test_build_isolated_registry_fails_closed_without_map():
    """Sans map key-id→client_id : refuse (ne donne pas tous les sites à chaque clé)."""
    with pytest.raises(SyncError, match="map missing"):
        build_isolated_registry(None, _ADVERSARIAL_DOMAINS, domain_ids_for_client=_db_ids)
    with pytest.raises(SyncError, match="map missing"):
        build_isolated_registry({}, _ADVERSARIAL_DOMAINS, domain_ids_for_client=_db_ids)


def test_adversarial_two_keys_two_clients_isolation():
    """key-a (client 7) et key-b (client 9) : pas de sites croisés (filtre DB)."""
    keyid_to_client = {"key-a": 7, "key-b": 9}
    reg = build_isolated_registry(
        keyid_to_client,
        _ADVERSARIAL_DOMAINS,
        domain_ids_for_client=_db_ids,
    )

    assert set(reg) == {"key-a", "key-b"}
    assert reg["key-a"]["tenant_id"] == "key-a"
    assert reg["key-a"]["allowed_sites"] == ["10", "11"]
    assert reg["key-a"]["unix_map"] == {"10": "web10", "11": "web11"}
    assert reg["key-b"]["tenant_id"] == "key-b"
    assert reg["key-b"]["allowed_sites"] == ["20"]  # alias 21 exclu
    assert reg["key-b"]["unix_map"] == {"20": "web20"}

    # Cross-tenant : aucun site de l'autre client.
    assert "20" not in reg["key-a"]["allowed_sites"]
    assert "10" not in reg["key-b"]["allowed_sites"]
    assert "11" not in reg["key-b"]["allowed_sites"]


def test_adversarial_cross_tenant_filter_only():
    only_a = filter_domains_by_domain_ids(_ADVERSARIAL_DOMAINS, _db_ids(7))
    only_b = filter_domains_by_domain_ids(_ADVERSARIAL_DOMAINS, _db_ids(9))
    assert {int(r["domain_id"]) for r in only_a} == {10, 11}
    assert {int(r["domain_id"]) for r in only_b} == {20, 21}
    assert not ({int(r["domain_id"]) for r in only_a} & {int(r["domain_id"]) for r in only_b})


def test_isolated_registry_refuses_key_with_no_domains():
    with pytest.raises(SyncError, match="no domains for ISPConfig client_id=99"):
        build_isolated_registry(
            {"orphan-key": 99},
            _ADVERSARIAL_DOMAINS,
            domain_ids_for_client=_db_ids,
        )


def test_isolated_registry_fails_closed_on_query_error():
    def boom(client_id: int) -> set[int]:
        raise RuntimeError("mysql down")

    with pytest.raises(SyncError, match="domain ownership query failed"):
        build_isolated_registry(
            {"key-a": 7},
            _ADVERSARIAL_DOMAINS,
            domain_ids_for_client=boom,
        )


def test_filter_domains_requires_domain_id_field():
    with pytest.raises(SyncError, match="missing domain_id"):
        filter_domains_by_domain_ids(
            [{"type": "vhost", "active": "y", "system_user": "web1"}],
            {1},
        )


def test_mysql_fetch_fails_closed_without_password():
    with pytest.raises(SyncError, match="YOUPII_PRINCIPALS_DB_PASSWORD"):
        mysql_fetch_domain_ids_for_client(1, {"YOUPII_PRINCIPALS_DB_USER": "ro"})


def test_mysql_fetch_fails_closed_on_remote_host():
    with pytest.raises(SyncError, match="localhost or Unix socket"):
        mysql_fetch_domain_ids_for_client(
            1,
            {
                "YOUPII_PRINCIPALS_DB_USER": "ro",
                "YOUPII_PRINCIPALS_DB_PASSWORD": "x",
                "YOUPII_PRINCIPALS_DB_HOST": "evil.example",
            },
        )


def test_mysql_fetch_fails_closed_on_client_id_zero():
    with pytest.raises(SyncError, match="invalid ISPConfig client_id"):
        mysql_fetch_domain_ids_for_client(
            0,
            {
                "YOUPII_PRINCIPALS_DB_USER": "ro",
                "YOUPII_PRINCIPALS_DB_PASSWORD": "x",
            },
        )


def test_domains_sql_filters_by_server_id():
    """DOMAINS_BY_CLIENT_SQL must pin wd.server_id (multi-node ISPConfig isolation)."""
    from youpii.principals_sync import DOMAINS_BY_CLIENT_SQL, resolve_ispc_server_id

    assert "wd.server_id = {server_id}" in DOMAINS_BY_CLIENT_SQL
    assert "sg.client_id = {client_id}" in DOMAINS_BY_CLIENT_SQL
    sql = DOMAINS_BY_CLIENT_SQL.format(client_id=7, server_id=1)
    assert "sg.client_id = 7" in sql
    assert "wd.server_id = 1" in sql
    assert resolve_ispc_server_id({}) == 1
    assert resolve_ispc_server_id({"YOUPII_ISPC_SERVER_ID": "2"}) == 2


def test_resolve_ispc_server_id_rejects_non_positive():
    from youpii.principals_sync import resolve_ispc_server_id

    with pytest.raises(SyncError, match="YOUPII_ISPC_SERVER_ID"):
        resolve_ispc_server_id({"YOUPII_ISPC_SERVER_ID": "0"})
    with pytest.raises(SyncError, match="YOUPII_ISPC_SERVER_ID"):
        resolve_ispc_server_id({"YOUPII_ISPC_SERVER_ID": "-1"})
    with pytest.raises(SyncError, match="YOUPII_ISPC_SERVER_ID"):
        resolve_ispc_server_id({"YOUPII_ISPC_SERVER_ID": "abc"})


def test_mysql_fetch_embeds_server_id_in_query(monkeypatch):
    """Negative: wrong/foreign server_id must appear in SQL (filter demonstrated)."""
    captured: list[str] = []

    class FakeProc:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kwargs):
        # cmd[-1] is the -e SQL argument
        captured.append(cmd[-1])
        return FakeProc()

    monkeypatch.setattr("youpii.principals_sync.subprocess.run", fake_run)
    ids = mysql_fetch_domain_ids_for_client(
        7,
        {
            "YOUPII_PRINCIPALS_DB_USER": "ro",
            "YOUPII_PRINCIPALS_DB_PASSWORD": "x",
            "YOUPII_ISPC_SERVER_ID": "99",
        },
    )
    assert ids == set()
    assert captured and "wd.server_id = 99" in captured[0]
    assert "sg.client_id = 7" in captured[0]


def test_mysql_fetch_fails_closed_on_invalid_server_id():
    with pytest.raises(SyncError, match="YOUPII_ISPC_SERVER_ID"):
        mysql_fetch_domain_ids_for_client(
            1,
            {
                "YOUPII_PRINCIPALS_DB_USER": "ro",
                "YOUPII_PRINCIPALS_DB_PASSWORD": "x",
                "YOUPII_ISPC_SERVER_ID": "0",
            },
        )


def test_build_registry_refuses_nonexistent_system_user(monkeypatch):
    """system_user absent de l'hôte → refuse (fail-closed)."""
    from youpii import principals_sync

    monkeypatch.setattr(principals_sync, "unix_user_exists", lambda name: name != "ghostweb")
    with pytest.raises(SyncError, match="system_user does not exist"):
        build_registry_from_domains(
            "key-a",
            [{"domain_id": 10, "type": "vhost", "active": "y", "system_user": "ghostweb"}],
        )


def test_isolated_registry_refuses_nonexistent_system_user(monkeypatch):
    from youpii import principals_sync

    monkeypatch.setattr(principals_sync, "unix_user_exists", lambda name: False)
    with pytest.raises(SyncError, match="system_user does not exist"):
        build_isolated_registry(
            {"key-a": 7},
            _ADVERSARIAL_DOMAINS,
            domain_ids_for_client=_db_ids,
        )
