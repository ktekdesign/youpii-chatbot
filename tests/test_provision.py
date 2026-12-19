"""Mise en ligne : ISPConfig et Cloudflare simulés (httpx.MockTransport), serveur SSH simulé."""

import json
import os
import tempfile
from pathlib import Path

import httpx
import pytest

from youpii import config
from youpii.plan import Brief
from youpii.provision import (
    Cloudflare,
    ISPConfig,
    OnlineSite,
    ProvisionConfig,
    ProvisionError,
    Provisioner,
    new_site,
    redact,
    slugify,
)

EXEMPLES = Path(__file__).parent.parent / "exemples"

ENV = {
    "YOUPII_ISPC_URL": "https://vps.test:8080/remote/json.php",
    "YOUPII_ISPC_USER": "youpii",
    "YOUPII_ISPC_PASSWORD": "secret",
    "YOUPII_CF_TOKEN": "cf-token",
    "YOUPII_CF_ZONE_ID": "zone1",
    "YOUPII_DOMAINE": "youpii.africa",
    "YOUPII_VPS_IP": "203.0.113.10",
    "YOUPII_SSH_KEY_ID": "youpii-docker",
}

def _site(name: str, domain: str) -> OnlineSite:
    """Site de test dont l'e-mail du client a été vérifié."""
    site = new_site(name, domain)
    site.email_compte = "client@exemple.org"
    return site


def brief() -> Brief:
    return Brief.model_validate_json((EXEMPLES / "brief_agence.json").read_text(encoding="utf-8"))


class FakeISPConfig:
    """Mémoire de ce qu'ISPConfig a reçu ; répond comme /remote/json.php."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.clients: dict[str, int] = {}
        self.domains: dict[str, int] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.query.decode()
        body = json.loads(request.content)
        self.calls.append((method, body))
        ok = lambda r: httpx.Response(200, json={"code": "ok", "message": "", "response": r})  # noqa: E731
        if method == "login":
            if body != {"username": "youpii", "password": "secret"}:
                return httpx.Response(200, json={"code": "remote_fault", "message": "login failed"})
            return ok("sess-1")
        assert body["session_id"] == "sess-1"
        if method == "client_get_by_username":
            cid = self.clients.get(body["username"])
            if not cid:  # comportement réel d'ISPConfig 3.2
                return httpx.Response(200, json={"code": "remote_fault", "message": "There is no user account for this user name."})
            return ok({"client_id": cid})
        if method == "client_get":
            return ok({"client_id": body["client_id"], "limit_web_domain": 1, "limit_database": "1",
                       "limit_mailbox": 0, "parent_client_id": 0, "password": "$1$hash"})
        if method == "client_update":
            return ok(1)
        if method == "client_add":
            self.clients[body["params"]["username"]] = 7
            return ok(7)
        if method == "sites_web_domain_get":
            key = body["primary_id"]
            if isinstance(key, dict):
                did = self.domains.get(key["domain"])
                return ok([{"domain_id": did}] if did else [])
            return ok({"domain_id": key, "document_root": "/var/www/clients/client7/web12/",
                       "system_user": "web12", "system_group": "client7"})
        if method == "sites_web_domain_add":
            self.domains[body["params"]["domain"]] = 12
            return ok(12)
        if method == "sites_database_user_add":
            return ok(3)
        if method in ("sites_database_add", "logout", "sites_web_domain_update"):
            return ok(True)
        raise AssertionError(method)

    def names(self) -> list[str]:
        return [m for m, _ in self.calls]


class FakeCloudflare:
    def __init__(self):
        self.records: dict[str, dict] = {}
        self.requests: list[tuple[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer cf-token"
        self.requests.append((request.method, request.url.path))
        if "/rulesets" in request.url.path:
            return self.rulesets(request)
        if request.url.path.endswith("/certificates"):
            body = json.loads(request.content)
            assert body["request_type"] == "origin-rsa" and "BEGIN CERTIFICATE REQUEST" in body["csr"]
            self.certificates = getattr(self, "certificates", []) + [body["hostnames"]]
            return httpx.Response(200, json={"success": True, "result": {"certificate": "-----BEGIN CERTIFICATE-----\nX\n"}})
        if request.url.path.endswith("/purge_cache"):
            self.purged = json.loads(request.content)["hosts"]
            return httpx.Response(200, json={"success": True, "result": {"id": "p"}})
        if request.method == "GET":
            name = request.url.params["name"]
            found = [self.records[name]] if name in self.records else []
            return httpx.Response(200, json={"success": True, "result": found})
        body = json.loads(request.content)
        record = {**body, "id": "rec1"}
        self.records[body["name"]] = record
        return httpx.Response(200, json={"success": True, "result": record})


    phases: dict

    @property
    def ruleset(self):
        return getattr(self, "phases", {}).get("http_config_settings")

    @ruleset.setter
    def ruleset(self, value):
        if not hasattr(self, "phases"):
            self.phases = {}
        self.phases["http_config_settings"] = value

    def rulesets(self, request):
        if not hasattr(self, "phases"):
            self.phases = {}
        path = request.url.path
        if "/phases/" in path:
            phase = path.split("/phases/")[1].split("/")[0]
        else:
            rid = path.split("/rulesets/")[1].split("/")[0]
            phase = next(p for p, rs in self.phases.items() if rs and rs["id"] == rid)
        ruleset = self.phases.get(phase)
        if request.method == "GET":
            if ruleset is None:
                return httpx.Response(404, json={"success": False, "errors": [{"message": "Could not find entrypoint ruleset"}]})
            return httpx.Response(200, json={"success": True, "result": ruleset})
        body = json.loads(request.content)
        if request.method == "PUT":
            ruleset = self.phases[phase] = {"id": "rs-" + phase, "rules": [{**r, "id": f"r{i}"} for i, r in enumerate(body["rules"])]}
        elif request.method == "POST":
            ruleset["rules"].append({**body, "id": f"rnew{len(ruleset['rules'])}"})
        elif request.method == "PATCH":
            rid = path.rsplit("/", 1)[1]
            ruleset["rules"] = [{**body, "id": rid} if r["id"] == rid else r for r in ruleset["rules"]]
        return httpx.Response(200, json={"success": True, "result": ruleset})


@pytest.fixture(autouse=True)
def _wordpress_classique(monkeypatch):
    """Tests écrits pour un WordPress par site ; ceux du cœur commun l'activent eux-mêmes."""
    monkeypatch.setattr(config, "WP_COMMUN", False)


class FakeShell:
    def __init__(self, installed: bool = False, files: tuple = ()):
        self.commands: list[str] = []
        self.stdins: list = []
        self.uploads: list[str] = []
        self.installed = installed
        # Fichiers wp-config.php présents sur le « serveur » (forme du site déjà installé).
        self.files = set(files)

    def run(self, command: str, timeout: int = 300, stdin=None) -> str:
        self.commands.append(command)
        from youpii.provision import command_allowed
        assert command_allowed(command), f"commande SSH hors liste blanche : {command[:200]}"
        self.stdins.append(stdin)
        if command.startswith("test -f ") and command.endswith("/wp-config.php") and command[8:] not in self.files:
            raise ProvisionError("absent")
        if command.endswith("core is-installed") and not self.installed:
            raise ProvisionError("pas installé")
        if "extension_loaded" in command:
            return "/usr/bin/php8.2\n"
        if "application-password create" in command:
            return "AbCd EfGh IjKl\n"
        return ""

    def upload(self, local: str, remote: str) -> None:
        self.uploads.append(remote)


def provisioner(
    ispc: FakeISPConfig,
    cf: FakeCloudflare,
    shell: FakeShell,
    *,
    map_path: Path | None = None,
    env: dict | None = None,
) -> Provisioner:
    values = dict(env or ENV)
    if map_path is None:
        fd, name = tempfile.mkstemp(prefix="keyid-client-", suffix=".map")
        os.close(fd)
        os.unlink(name)  # upsert crée le fichier ; évite une map vide corrupt
        map_path = Path(name)
    values["YOUPII_KEYID_CLIENT_MAP"] = str(map_path)
    cfg = ProvisionConfig.from_env(values)
    return Provisioner(
        cfg,
        ispc=ISPConfig(cfg.ispc_url, cfg.ispc_user, cfg.ispc_password, http=httpx.Client(transport=httpx.MockTransport(ispc.handler))),
        cloudflare=Cloudflare(cfg.cf_token, cfg.cf_zone_id, http=httpx.Client(transport=httpx.MockTransport(cf.handler))),
        shell_factory=lambda: shell,
        progress=lambda m: None,
        sleep=lambda s: None,
    )


def test_config_missing_values_are_listed():
    with pytest.raises(ProvisionError, match="YOUPII_CF_TOKEN"):
        ProvisionConfig.from_env({k: v for k, v in ENV.items() if k != "YOUPII_CF_TOKEN"})
    cfg = ProvisionConfig.from_env(ENV)
    assert cfg.ssh_host == "203.0.113.10" and cfg.ssh_user == "root"
    assert cfg.ssh_key_id == "youpii-docker"


def test_client_add_upserts_keyid_client_map(tmp_path):
    """Après client_add : ligne key-id:client_id atomique (Option 2)."""
    from youpii.keyid_client_map import load_keyid_client_map

    map_path = tmp_path / "keyid-client.map"
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    site = _site("studio-lagune", "youpii.africa")
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(ispc, cf, shell, map_path=map_path).run(brief(), site, str(zip_path))
    assert site.ispc_client_id == 7
    assert load_keyid_client_map(map_path) == {"youpii-docker": 7}
    if os.name == "posix":
        assert (map_path.stat().st_mode & 0o777) == 0o600


def test_client_add_fails_closed_without_ssh_key_id(tmp_path):
    map_path = tmp_path / "keyid-client.map"
    env = {k: v for k, v in ENV.items() if k != "YOUPII_SSH_KEY_ID"}
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    site = _site("studio-lagune", "youpii.africa")
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    with pytest.raises(ProvisionError, match="YOUPII_SSH_KEY_ID"):
        provisioner(ispc, cf, shell, map_path=map_path, env=env).run(brief(), site, str(zip_path))
    assert not map_path.exists()


def test_slug_and_site_names():
    assert slugify("KTEKDESIGN SARL") == "ktekdesign"
    assert slugify("École Les Écureuils") == "ecole-les-ecureuils"
    site = _site("studio-lagune", "youpii.africa")
    assert site.url == "https://studio-lagune.youpii.africa"
    assert site.ispc_username == "studiolagune"


def test_full_provisioning(tmp_path):
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    site = _site("studio-lagune", "youpii.africa")
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(ispc, cf, shell).run(brief(), site, str(zip_path))

    # Cloudflare : enregistrement A proxifié vers le VPS
    record = cf.records["studio-lagune.youpii.africa"]
    assert record["content"] == "203.0.113.10" and record["proxied"] is True

    # ISPConfig : client, site, base, dans cet ordre
    names = ispc.names()
    assert names[0] == "login" and names[-1] == "logout"
    for step in ("client_add", "sites_web_domain_add", "sites_database_user_add", "sites_database_add"):
        assert step in names
    client = dict(ispc.calls)["client_add"]["params"]
    assert client["limit_cron_type"] == "url" and client["locked"] == "n" and client["username"] == "studiolagune"
    web = dict(ispc.calls)["sites_web_domain_add"]
    assert web["client_id"] == 7 and web["params"]["domain"] == "studio-lagune.youpii.africa"
    assert web["params"]["pm_process_idle_timeout"] and "pm_max_requests" in web["params"]
    db = dict(ispc.calls)["sites_database_add"]["params"]
    assert db["parent_domain_id"] == 12 and db["database_user_id"] == 3 and db["database_name"] == "c7wp12"

    # Serveur : WordPress installé avec le thème, en tant qu'utilisateur du site
    joined = "\n".join(shell.commands)
    assert "/usr/bin/php8.2 /usr/local/bin/wp" in joined
    assert "web/.htaccess" in joined and "RewriteRule . /index.php" in joined
    assert "sudo -u web12" in joined and "--path=/var/www/clients/client7/web12/web" in joined
    assert "curl -fsSL https://fr.wordpress.org/latest-fr_FR.tar.gz || curl -fsSL https://wordpress.org/latest.tar.gz) | tar -xz -C /var/www/clients/client7/web12/web" in joined
    assert "--locale=fr_FR" in joined
    assert "--dbname=c7wp12" in joined and "HTTP_X_FORWARDED_PROTO" in joined
    assert "core install --url=https://studio-lagune.youpii.africa" in joined
    assert "theme install" in joined and "--activate" in joined and shell.uploads

    assert site.wp_app_password == "AbCd EfGh IjKl"
    assert site.etapes == ["dns", "client", "web", "database", "wordpress"]
    assert site.db_password and site.wp_admin_password and site.ispc_password
    # Aucun secret en argument (visible par les autres utilisateurs du serveur) : entrée standard.
    for secret in (site.db_password, site.wp_admin_password, site.purge_secret):
        assert secret not in joined
        assert any(secret in (i or "") for i in shell.stdins)
    assert "--dbpass=__YOUPII_DBPASS__" in joined and "--prompt=admin_password > /dev/null" in joined


def test_rerun_skips_done_steps(tmp_path):
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    site = _site("studio-lagune", "youpii.africa")
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    p = provisioner(ispc, cf, shell)
    p.run(brief(), site, str(zip_path))

    state = tmp_path / "en_ligne.json"
    site.save(state)
    again = OnlineSite.load(state)
    ispc.calls.clear()
    shell.commands.clear()
    p.run(brief(), again, str(zip_path))
    assert "client_add" not in ispc.names() and "sites_database_add" not in ispc.names()
    # WordPress déjà installé : seul le thème est remplacé par la version courante.
    assert not any("core install --url" in c or "tar -xz" in c for c in shell.commands)
    assert any("theme install" in c for c in shell.commands)
    assert again.etapes.count("wordpress") == 1


def test_existing_client_and_wordpress_are_reused(tmp_path):
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell(installed=True)
    ispc.clients["studiolagune"] = 9
    site = _site("studio-lagune", "youpii.africa")
    site.wp_admin_user = "admin-abc"
    site.client_existant = True  # client du compte vérifié
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(ispc, cf, shell).run(brief(), site, str(zip_path))
    assert "client_add" not in ispc.names() and site.ispc_client_id == 9
    # Un site de plus pour ce client : ses limites de sites et de bases augmentent de 1.
    update = next(b for m, b in ispc.calls if m == "client_update")
    assert update["client_id"] == 9 and update["params"]["limit_web_domain"] == 2
    assert update["params"]["limit_database"] == 2 and "password" not in update["params"]
    joined = "\n".join(shell.commands)
    assert "tar -xz" not in joined and "theme install" in joined


def test_ispconfig_error_is_readable():
    ispc = FakeISPConfig()
    client = ISPConfig("https://vps.test/remote/json.php", "youpii", "faux", http=httpx.Client(transport=httpx.MockTransport(ispc.handler)))
    with pytest.raises(ProvisionError, match="login failed"):
        client.login()


def test_cloudflare_a_lookup_filters_record_type():
    requests = []

    def handler(request):
        requests.append((request.method, dict(request.url.params)))
        if request.method == "GET":
            return httpx.Response(200, json={"success": True, "result": []})
        return httpx.Response(200, json={"success": True, "result": {"id": "a-record"}})

    cf = Cloudflare("cf-token", "zone1", http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert cf.ensure_a_record("site.youpii.africa", "203.0.113.10") == "a-record"
    assert requests[0][0] == "GET"
    assert requests[0][1]["type"] == "A"
    assert requests[1][0] == "POST"


def test_cloudflare_error_is_readable():
    def handler(request):
        return httpx.Response(403, json={"success": False, "errors": [{"message": "Authentication error"}]})

    cf = Cloudflare("t", "z", http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ProvisionError, match="Authentication error"):
        cf.ensure_a_record("a.youpii.africa", "1.2.3.4")


def test_passwords_hidden_in_errors():
    assert "s3cret" not in redact("wp core install --admin_password=s3cret --dbpass='s3cret'")


def test_cli_mettre_en_ligne(tmp_path, monkeypatch, capsys):
    """La commande enchaîne mise en ligne puis publication, et garde l'état pour reprendre."""
    import shutil

    from youpii import cli, config, parcours, provision, wordpress
    from youpii.plan import SitePlan
    from youpii.versions import VersionStore

    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    store = VersionStore(tmp_path, "studio")
    store.save(SitePlan.model_validate_json((EXEMPLES / "plan_agence.json").read_text(encoding="utf-8")))
    shutil.copy(EXEMPLES / "brief_agence.json", store.dir / "brief.json")

    def fake_run(self, brief, site, theme_zip):
        assert Path(theme_zip).exists()
        site.wp_admin_user, site.wp_app_password = "admin-x", "app pw"
        site.etapes += ["dns", "client", "web", "database", "wordpress"]
        return site

    published = {}

    class FakeWP:
        def __init__(self, url, user, pw):
            published["auth"] = (url, user, pw)

        def publish(self, plan, media_dir=None):
            published["pages"] = len(plan.pages)
            return wordpress.PublishResult(pages={"accueil": 1}, front_page_id=1, theme_active=True)

        def other_published_pages(self, keep):
            return [(2, "page-d-exemple")]

        def unpublish_page(self, page_id):
            published["retiree"] = page_id

    monkeypatch.setattr(provision.Provisioner, "run", fake_run)
    monkeypatch.setattr(wordpress, "WordPressClient", FakeWP)
    monkeypatch.setattr(parcours, "wait_online", lambda url: None)

    monkeypatch.setenv("YOUPII_COMPTES", str(tmp_path / "comptes.json"))
    with pytest.raises(SystemExit, match="vérifi"):  # aucun compte vérifié : refusé
        cli.main(["mettre-en-ligne", "studio"])
    with pytest.raises(SystemExit, match="pas un compte vérifié"):
        cli.main(["mettre-en-ligne", "studio", "--compte", "inconnu@exemple.org"])
    from youpii import comptes

    # Terminal interactif : vérification par code de l'e-mail du brief, puis publication.
    sent = []
    monkeypatch.setattr(comptes, "mail_ready", lambda: True)
    monkeypatch.setattr(comptes, "send_code_email", lambda e, c, *a: sent.append((e, c)))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    def fake_input(prompt):
        if prompt.startswith("Adresse"):
            return ""  # accepte l'e-mail du brief proposé
        return sent[-1][1]

    monkeypatch.setattr("builtins.input", fake_input)
    cli.main(["mettre-en-ligne", "studio"])
    brief_mail = sent[-1][0]
    assert comptes.find(brief_mail)["sites"] == ["studio"]

    comptes.add_site("client@exemple.org", "autre-site")
    # Un site n'appartient qu'à un compte : pas de publication pour le compte d'un autre client.
    with pytest.raises(SystemExit, match="autre compte"):
        cli.main(["mettre-en-ligne", "studio", "--compte", "client@exemple.org"])
    assert comptes.account_of("studio") == brief_mail
    cli.main(["mettre-en-ligne", "studio", "--compte", brief_mail])
    out = capsys.readouterr().out
    assert "https://studio.youpii.africa" in out
    assert published["auth"] == ("https://studio.youpii.africa", "admin-x", "app pw")
    assert published["retiree"] == 2
    assert OnlineSite.load(store.dir / "en_ligne.json").etapes[-1] == "wordpress"


def test_domain_given_as_url_is_cleaned():
    from youpii.provision import clean_domain

    assert ProvisionConfig.from_env({**ENV, "YOUPII_DOMAINE": "https://Youpi.KtekHosting.com/"}).domaine == "youpi.ktekhosting.com"
    assert clean_domain("ktekhosting.com") == "ktekhosting.com"
    with pytest.raises(ProvisionError, match="YOUPII_DOMAINE"):
        clean_domain("pas un domaine")


def test_ispconfig_sql_error_is_shortened():
    def handler(request):
        msg = "Data truncated for column 'limit_cron_type' at row 1 INSERT INTO `client` (`company_name`, ...) VALUES (...)"
        return httpx.Response(200, json={"code": "remote_fault", "message": msg})

    client = ISPConfig("https://vps.test/remote/json.php", "u", "p", http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ProvisionError) as err:
        client.login()
    assert "limit_cron_type" in str(err.value) and "INSERT" not in str(err.value)


def test_install_does_not_wait_on_non_database_errors(tmp_path):
    class Broken(FakeShell):
        def run(self, command, timeout=300, stdin=None):
            if "core install" in command:
                self.commands.append(command)
                raise ProvisionError("Error: extension mysqli manquante")
            return super().run(command, timeout, stdin)

    shell = Broken()
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    with pytest.raises(ProvisionError, match="mysqli"):
        provisioner(FakeISPConfig(), FakeCloudflare(), shell).run(brief(), _site("a", "youpii.africa"), str(zip_path))
    assert sum("core install" in c for c in shell.commands) == 1


def test_flexible_ssl_rule_lists_every_site():
    cf = FakeCloudflare()
    client = Cloudflare("cf-token", "zone1", http=httpx.Client(transport=httpx.MockTransport(cf.handler)))
    client.ensure_flexible_ssl("a.ktekhosting.com")
    client.ensure_flexible_ssl("b.ktekhosting.com")
    client.ensure_flexible_ssl("a.ktekhosting.com")  # déjà présent : rien ne change
    rules = cf.ruleset["rules"]
    assert len(rules) == 1
    assert rules[0]["expression"] == '(http.host in {"a.ktekhosting.com" "b.ktekhosting.com"})'
    assert rules[0]["action_parameters"] == {"ssl": "flexible"}


def test_flexible_ssl_keeps_other_rules():
    cf = FakeCloudflare()
    cf.ruleset = {"id": "rs1", "rules": [{"id": "x", "description": "Autre règle", "expression": "true"}]}
    client = Cloudflare("cf-token", "zone1", http=httpx.Client(transport=httpx.MockTransport(cf.handler)))
    client.ensure_flexible_ssl("a.ktekhosting.com")
    assert [r["description"] for r in cf.ruleset["rules"]] == ["Autre règle", Cloudflare.RULE_NAME]


def test_wordpress_is_downloaded_in_the_site_language(tmp_path):
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    b = brief().model_copy(update={"langue": "pt-BR"})
    provisioner(ispc, cf, shell).run(b, _site("studio-lagune", "youpii.africa"), str(zip_path))
    joined = "\n".join(shell.commands)
    assert "https://br.wordpress.org/latest-pt_BR.tar.gz" in joined and "--locale=pt_BR" in joined
    assert "fr_FR" not in joined


def test_never_reuses_another_clients_ispconfig_account(tmp_path):
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    ispc.clients["studiolagune"] = 9  # autre client, même nom
    site = _site("studio-lagune", "youpii.africa")
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(ispc, cf, shell).run(brief(), site, str(zip_path))
    assert site.ispc_username == "studiolagune2" and "client_add" in ispc.names()
    assert "client_update" not in ispc.names()


def test_never_takes_over_existing_site_or_dns(tmp_path):
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    cf.records["studio-lagune.youpii.africa"] = {"id": "x", "name": "studio-lagune.youpii.africa", "content": "1.2.3.4"}
    with pytest.raises(ProvisionError, match="déjà utilisée"):
        provisioner(ispc, cf, shell).run(brief(), _site("studio-lagune", "youpii.africa"), str(zip_path))
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    ispc.domains["studio-lagune.youpii.africa"] = 55
    with pytest.raises(ProvisionError, match="existe déjà"):
        provisioner(ispc, cf, shell).run(brief(), _site("studio-lagune", "youpii.africa"), str(zip_path))


def test_client_email_is_the_verified_account(tmp_path):
    # Brief sans e-mail (ex. hôpital) : ISPConfig refuse un client sans e-mail valide.
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    b = brief()
    b.coordonnees.email = "brief@exemple.org"  # jamais utilisé directement : pas vérifié
    site = _site("saint-luc", "youpii.africa")
    site.email_compte = "compte@exemple.org"
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(ispc, cf, shell).run(b, site, str(zip_path))
    assert dict(ispc.calls)["client_add"]["params"]["email"] == "compte@exemple.org"

    # Sans e-mail vérifié : rien n'est créé.
    ispc2, site2 = FakeISPConfig(), new_site("saint-luc", "youpii.africa")
    with pytest.raises(ProvisionError, match="non vérifiée"):
        provisioner(ispc2, FakeCloudflare(), FakeShell()).run(b, site2, str(zip_path))
    assert "client_add" not in ispc2.names()


def test_verified_email_priority(tmp_path, monkeypatch):
    from youpii import comptes
    from youpii.parcours import verified_email

    monkeypatch.setenv("YOUPII_COMPTES", str(tmp_path / "comptes.json"))
    b = brief()
    b.coordonnees.email = "brief@exemple.org"
    assert verified_email("s1", b) == ""  # e-mail du brief non vérifié : refusé
    comptes.add_site("brief@exemple.org", "autre")
    assert verified_email("s1", b) == ""  # compte ailleurs, mais pas vérifié dans CETTE session
    assert verified_email("s1", b, session_verified=["Brief@exemple.org"]) == "brief@exemple.org"
    comptes.add_site("compte@exemple.org", "s1")
    assert verified_email("s1", b, session_verified=["brief@exemple.org"]) == "compte@exemple.org"  # compte d'abord
    assert verified_email("s1", b, "session@exemple.org") == "session@exemple.org"  # session vérifiée d'abord


def test_aggressive_cache_rules_list_every_site_and_keep_other_rules():
    cf = FakeCloudflare()
    cf.phases = {"http_request_cache_settings": {"id": "rs-c", "rules": [{"id": "x", "description": "Autre", "expression": "true"}]}}
    client = Cloudflare("cf-token", "zone1", http=httpx.Client(transport=httpx.MockTransport(cf.handler)))
    client.ensure_cache_rules("a.ktekhosting.com")
    client.ensure_cache_rules("b.ktekhosting.com")
    n = len(cf.requests)
    client.ensure_cache_rules("a.ktekhosting.com")  # déjà là, mêmes réglages : rien n'est réécrit
    assert all(m == "GET" for m, _ in cf.requests[n:])
    rules = cf.phases["http_request_cache_settings"]["rules"]
    assert [r["description"] for r in rules] == ["Autre", Cloudflare.CACHE_PAGES, Cloudflare.CACHE_STATIC]
    pages, static = rules[1], rules[2]
    assert pages["expression"].startswith('(http.host in {"a.ktekhosting.com" "b.ktekhosting.com"}) and not (')
    assert '"/wp-admin"' in pages["expression"] and "wordpress_logged_in" in pages["expression"]
    assert pages["action_parameters"]["cache"] is True
    assert pages["action_parameters"]["edge_ttl"]["default"] == 7 * 24 * 3600
    assert static["action_parameters"]["browser_ttl"]["default"] == 365 * 24 * 3600
    assert '"woff2"' in static["expression"]
    # Les règles SSL (autre phase) ne sont pas touchées
    assert cf.ruleset is None


def test_cache_rule_is_rewritten_when_settings_change():
    cf = FakeCloudflare()
    client = Cloudflare("cf-token", "zone1", http=httpx.Client(transport=httpx.MockTransport(cf.handler)))
    client.ensure_cache_rules("a.ktekhosting.com")
    rules = cf.phases["http_request_cache_settings"]["rules"]
    rules[0]["action_parameters"] = {"cache": True}  # ancienne version des réglages
    client.ensure_cache_rules("a.ktekhosting.com")
    assert cf.phases["http_request_cache_settings"]["rules"][0]["action_parameters"]["edge_ttl"]


def test_purge_by_host(monkeypatch):
    from youpii import provision

    cf = FakeCloudflare()
    client = Cloudflare("cf-token", "zone1", http=httpx.Client(transport=httpx.MockTransport(cf.handler)))
    cfg = ProvisionConfig.from_env(ENV)
    site = _site("a", "youpii.africa")
    monkeypatch.undo()  # vrai purge_site (la fixture automatique le remplace)
    provision.purge_site(site, cfg, cf=client)
    assert cf.purged == ["a.youpii.africa"]


def test_provisioning_sets_cache_rules_and_purge_key(tmp_path):
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    site = _site("lagune", "youpii.africa")
    site.site_id = "studio-lagune"
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(ispc, cf, shell).run(brief(), site, str(zip_path))
    assert len(cf.phases["http_request_cache_settings"]["rules"]) == 2
    assert site.purge_secret
    cmd = next(c for c in shell.commands if "youpii_purge_key" in c)
    assert "/api/purge/studio-lagune" in "\n".join(shell.commands) and site.purge_secret not in cmd
    assert shell.stdins[shell.commands.index(cmd)] == site.purge_secret


def test_strict_ssl_installs_origin_certificate_before_rule(tmp_path, monkeypatch):
    from youpii import config

    monkeypatch.setattr(config, "SSL_MODE", "strict")
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path / "versions"))
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    site = _site("lagune", "youpii.africa")
    provisioner(ispc, cf, shell).run(brief(), site, str(zip_path))
    update = dict(ispc.calls)["sites_web_domain_update"]["params"]
    assert update["ssl"] == "y" and update["ssl_letsencrypt"] == "n" and "BEGIN CERTIFICATE" in update["ssl_cert"]
    assert "BEGIN RSA PRIVATE KEY" in update["ssl_key"] and "sys_userid" not in update
    assert cf.certificates == [["youpii.africa", "*.youpii.africa"]]
    rules = cf.ruleset["rules"]
    assert [r["description"] for r in rules] == [Cloudflare.RULE_NAMES["strict"]]
    assert rules[0]["action_parameters"] == {"ssl": "strict"} and "lagune.youpii.africa" in rules[0]["expression"]
    key = tmp_path / "ssl" / "youpii.africa.key"
    assert key.exists() and (key.stat().st_mode & 0o777) == 0o600
    assert "ssl_origine" in site.etapes
    # Un deuxième site réutilise le même certificat (aucune nouvelle demande)
    ispc2 = FakeISPConfig()
    provisioner(ispc2, cf, FakeShell()).run(brief(), _site("autre", "youpii.africa"), str(zip_path))
    assert len(cf.certificates) == 1


def test_cli_compte_requires_code_for_new_account(tmp_path, monkeypatch):
    from youpii import cli, comptes, config
    from youpii.plan import SitePlan
    from youpii.versions import VersionStore

    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    monkeypatch.setenv("YOUPII_COMPTES", str(tmp_path / "comptes.json"))
    VersionStore(tmp_path, "studio").save(
        SitePlan.model_validate_json((EXEMPLES / "plan_agence.json").read_text(encoding="utf-8")))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(SystemExit, match="non vérifiée"):
        cli.main(["compte", "nouveau@exemple.org", "--site", "studio"])
    assert comptes.find("nouveau@exemple.org") is None

    sent = []
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr(comptes, "mail_ready", lambda: True)
    monkeypatch.setattr(comptes, "send_code_email", lambda e, c, *a: sent.append((e, c)))
    monkeypatch.setattr("builtins.input", lambda prompt: sent[-1][1])
    cli.main(["compte", "nouveau@exemple.org", "--site", "studio"])
    assert comptes.find("nouveau@exemple.org")["sites"] == ["studio"]
    comptes.add_site("autre@exemple.org", "x")
    with pytest.raises(SystemExit, match="autre compte"):
        cli.main(["compte", "autre@exemple.org", "--site", "studio"])


def test_free_site_php_limits_cron_and_db_connections(tmp_path, monkeypatch):
    from youpii import config
    from youpii.provision import php_limits
    monkeypatch.setattr(config, "DB_CONNEXIONS_MAX", 15)
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    site = _site("studio-lagune", "youpii.africa")
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(ispc, cf, shell).run(brief(), site, str(zip_path))
    web = dict(ispc.calls)["sites_web_domain_add"]["params"]
    assert web["pm"] == "ondemand" and web["pm_max_children"] == config.PHP_PROCESSUS_GRATUIT
    assert "memory_limit = 256M" in web["custom_php_ini"] and "max_execution_time = 60" in web["custom_php_ini"]
    joined = "\n".join(shell.commands)
    assert "config set DISABLE_WP_CRON true --raw" in joined
    # Youpi vérifie seulement le cron système : il est installé par deploy/preparer-serveur.sh.
    assert "test -x /usr/local/bin/youpi-wpcron && test -f /etc/cron.d/youpi-wpcron" in joined
    assert not any("cat >" in c and ("/usr/local/bin" in c or "/etc/" in c) for c in shell.commands)
    from youpii.provision import server_setup_script
    script = server_setup_script()
    assert "flock -n /run/youpi-wpcron.lock" in script and 'sudo -u "$owner"' in script
    assert "sha512sum -c" in script and 'extension_loaded("mysqli")' in script
    import shlex
    db = shlex.split(next(c for c in shell.commands if "MAX_USER_CONNECTIONS" in c))
    assert db[:2] == ["mysql", "-NBe"] and db[-2:] == ["|", "mysql"]
    assert "WITH MAX_USER_CONNECTIONS 15" in db[2] and "User='c7u12'" in db[2] and "QUOTE(Host)" in db[2]
    assert "$h" not in joined  # aucun hôte lu dans MariaDB ne repasse par le shell
    assert '[ -L "$cfg" ]' in script and '[ -L "$dir" ]' in script
    assert web["disable_symlinknotowner"] == "y"
    assert any(c.startswith("sudo -u ") and "chmod 600" in c and "wp-config.php" in c for c in shell.commands)

    # Passage en Pro : plus de processus et de mémoire, autres réglages PHP gardés.
    pro_limits = php_limits(True, "upload_max_filesize = 64M\nmemory_limit = 128M")
    assert pro_limits["pm_max_children"] == config.PHP_PROCESSUS_PRO
    assert "upload_max_filesize = 64M" in pro_limits["custom_php_ini"]
    assert "memory_limit = 512M" in pro_limits["custom_php_ini"] and "128M" not in pro_limits["custom_php_ini"]


def test_invalid_php_memory_is_refused(monkeypatch):
    from youpii import config
    from youpii.provision import php_limits
    monkeypatch.setattr(config, "PHP_MEMOIRE_GRATUIT", "256M\nauto_prepend_file=/tmp/x")
    with pytest.raises(ProvisionError, match="mémoire PHP"):
        php_limits(False)


def test_login_challenge_rule_lists_sites(tmp_path):
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    site = _site("studio-lagune", "youpii.africa")
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(ispc, cf, shell).run(brief(), site, str(zip_path))
    rules = cf.phases["http_request_firewall_custom"]["rules"]
    assert len(rules) == 1 and rules[0]["action"] == "managed_challenge"
    assert rules[0]["expression"].startswith('(http.host in {"studio-lagune.youpii.africa"})')
    assert '"/wp-login.php"' in rules[0]["expression"] and "wp-json" not in rules[0]["expression"]


def test_defaults_come_from_environment(monkeypatch, tmp_path):
    """Les valeurs par défaut de Youpi se règlent par variables d'environnement."""
    import importlib

    from youpii import config
    monkeypatch.setenv("YOUPII_DISQUE_GRATUIT_MO", "2048")
    monkeypatch.setenv("YOUPII_WPCRON_MINUTES", "15")
    monkeypatch.setenv("YOUPII_CODE_MINUTES", "30")
    monkeypatch.setenv("YOUPII_INDICATIF_PAYS", "+225")
    try:
        importlib.reload(config)
        from youpii.provision import web_domain_params, wpcron_crontab
        assert config.DISQUE_GRATUIT_MO == 2048 and config.CODE_MINUTES == 30 and config.INDICATIF_PAYS == "225"
        assert "*/15 * * * *" in wpcron_crontab()
        params = web_domain_params(ProvisionConfig.from_env(ENV), "a.youpii.africa")
        assert params["hd_quota"] == 2048
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_pro_raises_disk_quota(monkeypatch):
    from youpii import config
    monkeypatch.setattr(config, "DISQUE_PRO_MO", 5120)
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    site = _site("studio-lagune", "youpii.africa")
    site.ispc_client_id, site.ispc_domain_id = 7, 12
    provisioner(ispc, cf, shell).apply_offer_limits(site, pro=True)
    update = dict(ispc.calls)["sites_web_domain_update"]["params"]
    assert update["hd_quota"] == 5120 and update["pm_max_children"] == config.PHP_PROCESSUS_PRO


def test_every_setting_is_documented_in_the_example_env():
    """Chaque variable YOUPII_* lue par Youpi figure dans deploy/youpii.env.exemple."""
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parent.parent
    used = set()
    for path in (root / "youpii").rglob("*.py"):
        used |= set(re.findall(r"YOUPII_[A-Z0-9_]*[A-Z0-9]\b", path.read_text(encoding="utf-8")))
    example = (root / "deploy" / "youpii.env.exemple").read_text(encoding="utf-8")
    ignored = {"YOUPII_PRIX_AN", "YOUPII_REDIS_URL", "YOUPII_DBPASS"}  # ancien nom, fixé par compose, marque interne
    missing = sorted(v for v in used - ignored if v not in example and not v.endswith(("SMTP", "TELEGRAM")))
    assert not missing, missing


# --- Cœur WordPress commun ------------------------------------------------------------------

def test_new_site_uses_shared_wordpress_core(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WP_COMMUN", True)
    ispc, cf, shell = FakeISPConfig(), FakeCloudflare(), FakeShell()
    site = _site("studio-lagune", "youpii.africa")
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(ispc, cf, shell).run(brief(), site, str(zip_path))
    joined = "\n".join(shell.commands)
    base = "/var/www/clients/client7/web12"

    # Pas de WordPress copié dans le site : WP-CLI travaille sur le cœur, avec la config du site.
    assert "tar -xz" not in joined and "config create" not in joined
    assert f"sudo -u web12 -- env -C {base} " in joined
    assert f"YOUPI_SITE_CONFIG={base}/private/wp-config.php" in joined
    assert "--path=/opt/youpi-wp/current core install" in joined
    assert "test -f /opt/youpi-wp/current/wp-load.php" in joined

    # Configuration dans private/, écrite par l'utilisateur du site, par l'entrée standard.
    i = next(k for k, c in enumerate(shell.commands) if f"{base}/private/wp-config.php" in c and "cat >" in c)
    assert shell.commands[i].startswith("sudo -u web12 -- sh -c ") and "umask 077" in shell.commands[i]
    cfg = shell.stdins[i]
    assert site.db_password in cfg and "define('DB_NAME', 'c7wp12');" in cfg
    assert f"define('WP_CONTENT_DIR', '{base}/web/wp-content');" in cfg
    assert "DISALLOW_FILE_EDIT" in cfg and "DISALLOW_FILE_MODS" not in cfg and "require_once ABSPATH" not in cfg
    assert "HTTP_X_FORWARDED_PROTO" in cfg
    assert f"chmod 600 {base}/private/wp-config.php" in joined
    assert f"--config-file={base}/private/wp-config.php" in joined  # DISABLE_WP_CRON
    for secret in (site.db_password, site.wp_admin_password, site.purge_secret):
        assert secret not in joined

    # Fichiers d'entrée et wp-content du site, sans lien symbolique.
    entries = [shell.stdins[k] for k, c in enumerate(shell.commands) if c.endswith(f"{base}/web/index.php'")]
    assert entries and "require '/opt/youpi-wp/current/wp-blog-header.php';" in entries[0]
    assert f"{base}/web/wp-content/uploads" in joined and "ln -s" not in joined
    assert "web/.htaccess" in joined

    # ISPConfig : /wp-admin et /wp-includes depuis le cœur, PHP-FPM du site, open_basedir.
    update = [b for n, b in ispc.calls if n == "sites_web_domain_update"][-1]["params"]
    assert "Alias /wp-admin /opt/youpi-wp/current/wp-admin" in update["apache_directives"]
    assert "proxy:unix:/var/lib/php8.4-fpm/web12.sock|fcgi://localhost" in update["apache_directives"]
    assert update["php_open_basedir"].endswith("/opt/youpi-wp")


def test_existing_classic_site_keeps_its_wordpress(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WP_COMMUN", True)
    shell = FakeShell(installed=True, files=("/var/www/clients/client7/web12/web/wp-config.php",))
    site = _site("studio-lagune", "youpii.africa")
    site.wp_app_password = "deja"
    zip_path = tmp_path / "theme.zip"
    zip_path.write_bytes(b"zip")
    provisioner(FakeISPConfig(), FakeCloudflare(), shell).run(brief(), site, str(zip_path))
    joined = "\n".join(shell.commands)
    assert "--path=/var/www/clients/client7/web12/web" in joined and "/opt/youpi-wp" not in joined


def test_pilot_sites_and_directive_merge(monkeypatch):
    from youpii import wp_commun

    monkeypatch.setattr(config, "WP_COMMUN_PILOTES", {"pilote.youpihosting.com"})
    web = {"document_root": "/var/www/clients/client3/web9/", "domain": "pilote.youpihosting.com",
           "domain_id": 9, "system_user": "web9"}
    block = wp_commun.apache_directives(web)
    assert "/opt/youpi-wp/current-pilote/wp-admin" in block
    assert "current-pilote/wp-blog-header.php" in wp_commun.entree("index.php", web["domain"])
    merged = wp_commun.merge_directives("Header set X-Test 1\n" + block + "\n", block)
    assert merged.count(wp_commun.DEBUT) == 1 and merged.startswith("Header set X-Test 1")
    assert wp_commun.merge_open_basedir("/a:/opt/youpi-wp") == "/a:/opt/youpi-wp"
    with pytest.raises(ValueError):
        wp_commun.base_of({"document_root": "/etc"})


def test_shared_core_server_side_tools():
    from youpii import garde_ssh, wp_commun
    from youpii.provision import server_setup_script

    script = server_setup_script()
    assert "/usr/local/sbin/youpi-wp-coeur preparer" in script
    assert "private/wp-config.php" in script and "YOUPI_SITE_CONFIG" in script  # youpi-wpcron
    coeur = wp_commun.coeur_script()
    assert "sha1sum -c" in coeur and "mysqldump" in coeur and "mv -T" in coeur and ".production" in coeur
    assert "Require all denied" in coeur and "posix_geteuid" in coeur and "update_core" in coeur
    assert "__DIR__COMMUN" not in coeur
    # Youpi ne peut que tester la présence du cœur : ni installer ni basculer une version.
    assert garde_ssh.command_allowed("test -f /opt/youpi-wp/current/wp-load.php")
    assert not garde_ssh.command_allowed("/usr/local/sbin/youpi-wp-coeur basculer 7.3")
    assert not garde_ssh.command_allowed("test -f /etc/shadow")
