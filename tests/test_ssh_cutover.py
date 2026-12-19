"""Cutover contrôlé garde_ssh → ssh_dispatcher (switch défaut OFF + fixtures map/clients)."""

from __future__ import annotations

import uuid

import pytest

from youpii.keyid_client_map import upsert_keyid_client_map, load_keyid_client_map
from youpii.principals_sync import build_isolated_registry
from youpii.ssh_cutover import (
    BACKEND_DISPATCHER,
    BACKEND_GARDE,
    ENV_NAME,
    cutover_enabled,
    select_forced_backend,
)
from youpii.ssh_dispatcher import Principal, handle, resolve_site, PROTOCOL_VERSION
from youpii.ssh_principal_bootstrap import principal_from_entry


# Fixtures adversarial : deux clients ISPConfig / deux key-ids (Option 2).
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


def _req(site_id: str, operation: str = "site.inspect") -> dict:
    return {
        "version": PROTOCOL_VERSION,
        "request_id": str(uuid.uuid4()),
        "operation": operation,
        "site_id": site_id,
        "params": {},
    }


# --- Switch / sélection backend ---


def test_default_cutover_off_missing_flag_and_env(tmp_path):
    flag = tmp_path / "use-ssh-dispatcher"
    envf = tmp_path / "youpii.env"
    envf.write_text("# no cutover\n", encoding="utf-8")
    assert cutover_enabled(flag_path=flag, env_file=envf, environ={}) is False
    assert select_forced_backend("key-a", flag_path=flag, env_file=envf, environ={}) == BACKEND_GARDE


def test_legacy_without_key_id_even_if_cutover_on(tmp_path):
    flag = tmp_path / "use-ssh-dispatcher"
    flag.write_text("", encoding="utf-8")
    assert select_forced_backend("", flag_path=flag, env_file=tmp_path / "missing") == BACKEND_GARDE
    assert select_forced_backend("  ", cutover=True) == BACKEND_GARDE


def test_flag_file_enables_dispatcher_with_key_id(tmp_path):
    flag = tmp_path / "use-ssh-dispatcher"
    flag.write_text("", encoding="utf-8")
    envf = tmp_path / "youpii.env"
    assert select_forced_backend("key-a", flag_path=flag, env_file=envf, environ={}) == BACKEND_DISPATCHER


def test_env_file_enables_dispatcher_with_key_id(tmp_path):
    flag = tmp_path / "use-ssh-dispatcher"
    envf = tmp_path / "youpii.env"
    envf.write_text(f"{ENV_NAME}=1\n", encoding="utf-8")
    assert cutover_enabled(flag_path=flag, env_file=envf, environ={}) is True
    assert select_forced_backend("key-b", flag_path=flag, env_file=envf, environ={}) == BACKEND_DISPATCHER


def test_env_file_zero_is_off(tmp_path):
    flag = tmp_path / "absent-flag"
    envf = tmp_path / "youpii.env"
    envf.write_text(f"{ENV_NAME}=0\n", encoding="utf-8")
    assert cutover_enabled(flag_path=flag, env_file=envf, environ={}) is False


def test_rollback_remove_flag_returns_garde(tmp_path):
    flag = tmp_path / "use-ssh-dispatcher"
    flag.write_text("", encoding="utf-8")
    envf = tmp_path / "youpii.env"
    assert select_forced_backend("key-a", flag_path=flag, env_file=envf, environ={}) == BACKEND_DISPATCHER
    flag.unlink()
    assert select_forced_backend("key-a", flag_path=flag, env_file=envf, environ={}) == BACKEND_GARDE


def test_process_environ_ignored_when_environ_empty_dict(tmp_path, monkeypatch):
    """Wrapper passe environ={{}} : une var process ne doit pas activer le cutover."""
    monkeypatch.setenv(ENV_NAME, "1")
    flag = tmp_path / "no-flag"
    envf = tmp_path / "youpii.env"
    envf.write_text("# empty\n", encoding="utf-8")
    assert cutover_enabled(flag_path=flag, env_file=envf, environ={}) is False


def test_cli_prints_backend(tmp_path, capsys):
    from youpii.ssh_cutover import main as cutover_main

    flag = tmp_path / "use-ssh-dispatcher"
    flag.write_text("", encoding="utf-8")
    envf = tmp_path / "youpii.env"
    rc = cutover_main(["--key-id", "key-a", "--flag-file", str(flag), "--env-file", str(envf)])
    assert rc == 0
    assert capsys.readouterr().out.strip() == BACKEND_DISPATCHER


# --- E2E fixtures map + clients → dispatcher path ---


@pytest.fixture
def isolated_registry(tmp_path):
    """Map key-a→7 / key-b→9 + registre isolé (comme Option 2 sync)."""
    map_path = tmp_path / "keyid-client.map"
    upsert_keyid_client_map("key-a", 7, path=map_path, require_root=False)
    upsert_keyid_client_map("key-b", 9, path=map_path, require_root=False)
    mapping = load_keyid_client_map(map_path)
    assert mapping == {"key-a": 7, "key-b": 9}
    reg = build_isolated_registry(
        mapping,
        _ADVERSARIAL_DOMAINS,
        domain_ids_for_client=_db_ids,
    )
    return reg


def test_e2e_cutover_off_keeps_garde_backend(isolated_registry, tmp_path):
    """Cutover OFF : même avec key-id + registre multi-client, backend = garde_ssh."""
    assert "key-a" in isolated_registry
    flag = tmp_path / "no-flag"
    envf = tmp_path / "youpii.env"
    envf.write_text(f"{ENV_NAME}=0\n", encoding="utf-8")
    assert select_forced_backend("key-a", flag_path=flag, env_file=envf, environ={}) == BACKEND_GARDE
    assert select_forced_backend("key-b", flag_path=flag, env_file=envf, environ={}) == BACKEND_GARDE


def test_e2e_cutover_on_dispatcher_isolates_clients(isolated_registry, tmp_path, monkeypatch):
    """Cutover ON + key-id : dispatcher consomme Principal isolé ; cross-tenant refusé."""
    # Isoler du gate VPS éventuel (/etc/youpii/allow-resolve-site).
    monkeypatch.setattr(
        "youpii.ssh_dispatcher.RESOLVE_SITE_GATE_PATH",
        tmp_path / "absent-allow-resolve-site",
    )
    flag = tmp_path / "use-ssh-dispatcher"
    flag.write_text("", encoding="utf-8")
    assert select_forced_backend("key-a", flag_path=flag, env_file=tmp_path / "e") == BACKEND_DISPATCHER

    principal_a = principal_from_entry("key-a", isolated_registry["key-a"])
    principal_b = principal_from_entry("key-b", isolated_registry["key-b"])

    assert principal_a.allowed_site_ids == frozenset({"10", "11"})
    assert principal_b.allowed_site_ids == frozenset({"20"})
    assert not (principal_a.allowed_site_ids & principal_b.allowed_site_ids)

    # Cross-tenant via dispatcher handle.
    cross = handle(_req("20"), principal=principal_a)
    assert cross["error"] == "site_resolution_failed"
    cross_b = handle(_req("10"), principal=principal_b)
    assert cross_b["error"] == "site_resolution_failed"

    # Site autorisé : gate resolve_site OFF → fail-closed malgré unix_map.
    assert principal_a.unix_user_for("10") == "web10"
    own = handle(_req("10"), principal=principal_a)
    assert own["error"] == "site_resolution_failed"
    with pytest.raises(PermissionError, match="server-side site registry not available"):
        resolve_site("10", principal_a)
    with pytest.raises(PermissionError, match="site not authorized"):
        resolve_site("20", principal_a)


def test_e2e_cutover_on_resolve_gate_allows_own_site(isolated_registry, tmp_path, monkeypatch):
    """Cutover + gate resolve_site : site.inspect OK pour site propre, refuse cross."""
    flag = tmp_path / "use-ssh-dispatcher"
    flag.write_text("", encoding="utf-8")
    assert select_forced_backend("key-a", flag_path=flag, env_file=tmp_path / "e") == BACKEND_DISPATCHER

    gate = tmp_path / "allow-resolve-site"
    gate.write_text("", encoding="utf-8")
    monkeypatch.setattr("youpii.ssh_dispatcher.RESOLVE_SITE_GATE_PATH", gate)

    principal_a = principal_from_entry("key-a", isolated_registry["key-a"])
    principal_b = principal_from_entry("key-b", isolated_registry["key-b"])

    ok = handle(_req("10"), principal=principal_a)
    assert ok["success"] is True
    assert ok["unix_user"] == "web10"

    prepare_ok = handle(_req("10", operation="site.prepare"), principal=principal_a)
    assert prepare_ok["success"] is True
    assert prepare_ok["unix_user"] == "web10"
    assert prepare_ok["prepared"] is True

    cross = handle(_req("20"), principal=principal_a)
    assert cross["error"] == "site_resolution_failed"
    cross_b = handle(_req("10"), principal=principal_b)
    assert cross_b["error"] == "site_resolution_failed"
    prepare_cross = handle(_req("20", operation="site.prepare"), principal=principal_a)
    assert prepare_cross["error"] == "site_resolution_failed"


def test_e2e_cutover_on_without_key_id_stays_legacy(isolated_registry, tmp_path):
    """Flag ON mais pas de --key-id → legacy (pas de confiance client / pas de Principal)."""
    del isolated_registry  # fixture used for realism of multi-client world
    flag = tmp_path / "use-ssh-dispatcher"
    flag.write_text("", encoding="utf-8")
    assert select_forced_backend("", flag_path=flag, env_file=tmp_path / "e") == BACKEND_GARDE


def test_e2e_dispatcher_rejects_unauthenticated_even_when_cutover_on():
    """Sans Principal session : dispatcher refuse (cutover n'ouvre pas le shell libre)."""
    result = handle(_req("10"), principal=None)
    assert result["error"] == "unauthenticated"


def test_garde_ssh_module_still_importable():
    """Neutralisation permanente interdite : garde_ssh reste utilisable."""
    from youpii import garde_ssh

    assert garde_ssh.command_allowed("true")
    assert not garde_ssh.command_allowed("cat /etc/shadow")
