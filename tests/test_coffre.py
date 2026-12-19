import pytest

from youpii import coffre
from youpii.provision import ProvisionConfig


def test_secret_file_wins_over_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("YOUPII_SECRETS_DIR", str(tmp_path))
    monkeypatch.setenv("YOUPII_CF_TOKEN", "depuis-env")
    assert coffre.lire("YOUPII_CF_TOKEN") == "depuis-env"
    (tmp_path / "YOUPII_CF_TOKEN").write_text("depuis-fichier\n")
    assert coffre.lire("YOUPII_CF_TOKEN") == "depuis-fichier"
    # Un nom qui n'est pas un secret connu n'est jamais lu dans le dossier.
    (tmp_path / "YOUPII_DOMAINE").write_text("piege.com")
    monkeypatch.delenv("YOUPII_DOMAINE", raising=False)
    assert coffre.lire("YOUPII_DOMAINE") == ""


def test_explicit_file_variable(tmp_path, monkeypatch):
    f = tmp_path / "cle"
    f.write_text("abc")
    monkeypatch.setenv("PIXABAY_API_KEY_FILE", str(f))
    assert coffre.lire("PIXABAY_API_KEY") == "abc"
    monkeypatch.setenv("PIXABAY_API_KEY_FILE", str(tmp_path / "absent"))
    with pytest.raises(RuntimeError, match="introuvable"):
        coffre.lire("PIXABAY_API_KEY")


def test_provision_config_reads_secret_files(tmp_path, monkeypatch):
    monkeypatch.setenv("YOUPII_SECRETS_DIR", str(tmp_path))
    for name, value in {"YOUPII_ISPC_URL": "https://127.0.0.1:8080/remote/json.php",
                        "YOUPII_CF_ZONE_ID": "z", "YOUPII_DOMAINE": "youpihosting.com",
                        "YOUPII_VPS_IP": "203.0.113.10"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("YOUPII_ISPC_USER", raising=False)
    monkeypatch.delenv("YOUPII_ISPC_PASSWORD", raising=False)
    monkeypatch.delenv("YOUPII_CF_TOKEN", raising=False)
    (tmp_path / "YOUPII_ISPC_USER").write_text("youpi")
    (tmp_path / "YOUPII_ISPC_PASSWORD").write_text("mdp")
    (tmp_path / "YOUPII_CF_TOKEN").write_text("jeton")
    cfg = ProvisionConfig.from_env()
    assert cfg.ispc_user == "youpi" and cfg.ispc_password == "mdp" and cfg.cf_token == "jeton"


def test_principals_db_password_in_secrets_list():
    assert "YOUPII_PRINCIPALS_DB_PASSWORD" in coffre.SECRETS


def test_secret_unreadable_fails_closed(tmp_path, monkeypatch):
    """Fichier coffre présent mais PermissionError → RuntimeError (pas fallback env)."""
    monkeypatch.setenv("YOUPII_SECRETS_DIR", str(tmp_path))
    monkeypatch.setenv("YOUPII_PRINCIPALS_DB_PASSWORD", "depuis-env-ne-doit-pas-gagner")
    secret = tmp_path / "YOUPII_PRINCIPALS_DB_PASSWORD"
    secret.write_text("dans-coffre")

    def boom(*_a, **_k):
        raise PermissionError("denied")

    monkeypatch.setattr(type(secret), "read_text", boom)
    with pytest.raises(RuntimeError, match="illisible"):
        coffre.lire("YOUPII_PRINCIPALS_DB_PASSWORD")
