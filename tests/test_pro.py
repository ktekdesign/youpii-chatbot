"""Offre Pro (domaine propre, e-mails) et expiration, avec ISPConfig, Cloudflare et SSH simulés."""

import datetime

import pytest

from youpii import comptes, config, expiration, offre, parcours, pro
from youpii.provision import OnlineSite, ProvisionConfig, ProvisionError, Provisioner

ENV = {
    "YOUPII_ISPC_URL": "https://vps.test:8080/remote/json.php", "YOUPII_ISPC_USER": "youpii",
    "YOUPII_ISPC_PASSWORD": "secret", "YOUPII_CF_TOKEN": "cf", "YOUPII_CF_ZONE_ID": "zone1",
    "YOUPII_DOMAINE": "youpii.africa", "YOUPII_VPS_IP": "203.0.113.10", "YOUPII_WP_PHP": "php",
}


class FakeISPC:
    def __init__(self):
        self.calls = []
        self.next_id = 100

    def call(self, method, **params):
        self.calls.append((method, params))
        if method == "client_get":
            return {"client_id": params["client_id"], "limit_web_aliasdomain": 0, "limit_maildomain": 0,
                    "limit_mailbox": 0, "limit_mailquota": -1, "parent_client_id": 0, "password": "x"}
        if method == "sites_web_domain_get":
            return {"domain_id": 12, "domain": "s.youpii.africa", "document_root": "/var/www/clients/client7/web12/",
                    "system_user": "web12", "system_group": "client7", "sys_userid": 1}
        if method == "mail_domain_get":
            return {"domain_id": params["primary_id"], "domain": "atelier.com", "active": "y", "dkim": "y"}
        if method == "mail_user_get":
            return {"mailuser_id": params["primary_id"], "email": "x", "password": "$hash"}
        if method in ("sites_database_get",):
            return [{"database_id": 3}]
        if method in ("sites_database_user_get",):
            return [{"database_user_id": 4}]
        if method.endswith("_add"):
            self.next_id += 1
            return self.next_id
        return True

    def logout(self):
        pass

    taken = {}

    def web_domain_by_name(self, domain):
        return {"domain_id": self.taken[domain]} if domain in self.taken else None

    def names(self):
        return [m for m, _ in self.calls]


class FakeZone:
    def __init__(self):
        self.records = []

    def ensure_a_record(self, name, ip):
        self.records.append(("A", name, ip))

    def ensure_flexible_ssl(self, name):
        self.records.append(("SSL", name))

    def ensure_ssl(self, name, mode="flexible"):
        self.records.append(("SSL", name, mode))

    def origin_certificate(self, hostnames):
        self.records.append(("CERT", tuple(hostnames)))
        return "CERT-PEM", "KEY-PEM"

    def ensure_cache_rules(self, name):
        self.records.append(("CACHE", name))

    def ensure_login_challenge(self, name):
        self.records.append(("LOGIN", name))

    def ensure_record(self, kind, name, content, priority=None):
        self.records.append((kind, name, content))


class FakeCF:
    def worker_routes(self):
        return []

    def __init__(self, zone=None):
        self.zone_obj = zone
        self.deleted = []

    def zone_for(self, domain):
        return self.zone_obj

    def delete_record(self, name):
        self.deleted.append(name)


class FakeShell:
    def __init__(self):
        self.commands = []

    def run(self, command, timeout=300, stdin=None):
        self.commands.append(command)
        from youpii.provision import command_allowed
        assert command_allowed(command), f"commande SSH hors liste blanche : {command[:200]}"
        return ""


@pytest.fixture
def site(tmp_path, monkeypatch, plan):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path / "versions"))
    monkeypatch.setenv("YOUPII_COMPTES", str(tmp_path / "comptes.json"))
    monkeypatch.setattr(config, "MAIL_HOTE", "mail.youpii.africa")
    monkeypatch.setattr(config, "PRO_EXTENSIONS", [])
    st = parcours.store("s")
    st.save(plan)
    OnlineSite(url="https://s.youpii.africa", domain="s.youpii.africa", ispc_client_id=7, ispc_domain_id=12,
               db_name="c7wp12", db_user="c7u12",
               etapes=["dns", "client", "web", "database", "wordpress"]).save(st.dir / "en_ligne.json")
    offre.record_free("s")
    comptes.add_site("ama@exemple.bj", "s")
    return "s"


def provisioner(zone=None):
    shell = FakeShell()
    prov = Provisioner(ProvisionConfig.from_env(ENV), ispc=FakeISPC(), cloudflare=FakeCF(zone),
                       shell_factory=lambda: shell, progress=lambda m: None, sleep=lambda s: None)
    return prov, shell


def test_activate_requires_payment_and_allowed_extension(site, monkeypatch):
    prov, _ = provisioner()
    with pytest.raises(ProvisionError, match="offre Pro"):
        pro.activate(site, "atelier.com", prov=prov)
    offre.set_formule(site, "payant")
    monkeypatch.setattr(config, "PRO_EXTENSIONS", ["bj", "com"])
    with pytest.raises(ProvisionError, match="Extension"):
        pro.activate(site, "atelier.org", prov=prov)
    assert pro.extension_allowed("atelier.com.bj") and not pro.extension_allowed("atelier.org")


def test_activate_with_cloudflare_zone(site):
    offre.set_formule(site, "payant")
    zone = FakeZone()
    prov, shell = provisioner(zone)
    result = pro.activate(site, "www.Atelier.com", prov=prov)
    assert result.bascule and result.url == "https://atelier.com" and not result.dns_a_faire
    assert ("A", "atelier.com", "203.0.113.10") in zone.records and ("MX", "atelier.com", "mail.youpii.africa") in zone.records
    names = prov.ispc.names()
    update = dict(prov.ispc.calls)["sites_web_domain_update"]
    assert update["params"]["domain"] == "atelier.com" and update["params"].get("ssl_letsencrypt") != "y"
    assert "sys_userid" not in update["params"]
    alias = dict(prov.ispc.calls)["sites_web_aliasdomain_add"]["params"]
    assert alias["domain"] == "s.youpii.africa" and alias["redirect_path"] == "https://atelier.com/"
    assert "mail_domain_add" in names
    mail = dict(prov.ispc.calls)["mail_domain_add"]["params"]
    assert mail["dkim"] == "y" and "BEGIN RSA PRIVATE KEY" in mail["dkim_private"]
    dkim = [r for r in zone.records if r[1] == "default._domainkey.atelier.com"]
    assert dkim and dkim[0][2].startswith("v=DKIM1; t=s; k=rsa; p=MII")
    assert ("TXT", "_dmarc.atelier.com", "v=DMARC1; p=quarantine; adkim=r; aspf=r") in zone.records
    assert any("search-replace https://s.youpii.africa https://atelier.com" in c for c in shell.commands)
    updates = [c[1]["params"] for c in prov.ispc.calls if c[0] == "sites_web_domain_update"]
    assert updates[0]["pm_max_children"] == config.PHP_PROCESSUS_PRO and "memory_limit = 512M" in updates[0]["custom_php_ini"]
    assert offre.read(site).get("php_pro") is True
    data = offre.read(site)
    assert data["domaine"] == "atelier.com" and data["mail_domain_id"] and data["ancien_domaine"] == "s.youpii.africa"
    assert OnlineSite.load(parcours.store(site).dir / "en_ligne.json").url == "https://atelier.com"
    # Relancer ne refait rien
    prov2, shell2 = provisioner(zone)
    assert pro.activate(site, "atelier.com", prov=prov2).bascule and not shell2.commands
    assert "sites_web_domain_update" not in prov2.ispc.names()


def test_activate_waits_for_dns_then_uses_letsencrypt(site):
    offre.set_formule(site, "payant")
    prov, shell = provisioner()
    result = pro.activate(site, "atelier.bj", prov=prov, points_to=lambda d, ip: False)
    assert not result.bascule and any("203.0.113.10" in r for r in result.dns_a_faire)
    assert "sites_web_domain_update" not in prov.ispc.names() and not shell.commands
    subject, body = pro.confirmation_mail(site, result, "atelier.bj")
    assert result.fin in body and "atelier.bj" in body and "MX" in body
    prov, shell = provisioner()
    result = pro.activate(site, "atelier.bj", prov=prov, points_to=lambda d, ip: True)
    assert result.bascule
    assert dict(prov.ispc.calls)["sites_web_domain_update"]["params"]["ssl_letsencrypt"] == "y"
    # Pas de Cloudflare : le client reçoit aussi les enregistrements DKIM et DMARC à créer
    assert any("default._domainkey.atelier.bj" in r and "v=DKIM1" in r for r in result.dns_a_faire)
    assert any("_dmarc.atelier.bj" in r for r in result.dns_a_faire)


def test_confirmation_goes_to_account(site):
    offre.set_formule(site, "payant", "2027-12-31")
    sent = []
    result = pro.ProResult("https://atelier.com", "atelier.com", "2027-12-31", bascule=True)
    assert pro.send_confirmation(site, result, "atelier.com", send=lambda *a: sent.append(a)) == "ama@exemple.bj"
    assert "2027-12-31" in sent[0][2] and "5 " in sent[0][2]


def test_mailboxes_limit_and_size(site, monkeypatch):
    offre.set_formule(site, "payant")
    prov, _ = provisioner(FakeZone())
    pro.activate(site, "atelier.com", prov=prov)
    monkeypatch.setattr(config, "PRO_EMAILS", 2)
    monkeypatch.setattr(config, "PRO_EMAIL_GO", 5)
    email, pwd = pro.create_mailbox(site, "Contact", prov=prov)
    assert email == "contact@atelier.com" and len(pwd) >= 12
    params = dict(prov.ispc.calls)["mail_user_add"]["params"]
    assert params["quota"] == 5 * 1024 ** 3 and params["login"] == email
    for bad, err in (("contact", "existe"), ("x y", "invalide")):
        with pytest.raises(pro.MailboxError, match=err):
            pro.create_mailbox(site, bad, prov=prov)
    pro.create_mailbox(site, "info", prov=prov)
    with pytest.raises(pro.MailboxError, match="limite"):
        pro.create_mailbox(site, "ventes", prov=prov)
    assert pro.reset_mailbox_password(site, email, prov=prov)
    assert dict(prov.ispc.calls)["mail_user_update"]["params"]["password"] != "$hash"
    pro.delete_mailbox(site, email, prov=prov)
    assert pro.mailboxes(site) == ["info@atelier.com"]


def test_free_site_has_no_mailboxes(site):
    with pytest.raises(pro.MailboxError, match="pas_pro"):
        pro.create_mailbox(site, "contact", prov=provisioner()[0])


def test_expiration_reminders_then_deletion(site, monkeypatch):
    monkeypatch.setattr(config, "RAPPELS_JOURS", [30, 7])
    monkeypatch.setattr(config, "PRO_GRACE_JOURS", 0)
    fin = datetime.date.fromisoformat(offre.read(site)["fin"])
    sent, deleted = [], []
    send = lambda to, subject, body: sent.append((to, subject, body))  # noqa: E731
    delete = deleted.append

    assert expiration.run(apply=True, today=fin - datetime.timedelta(days=60), send=send, delete=delete) == []
    acts = expiration.run(apply=True, today=fin - datetime.timedelta(days=20), send=send, delete=delete)
    assert [a.kind for a in acts] == ["rappel_gratuit"] and sent[-1][0] == "ama@exemple.bj"
    # Pas deux fois le même rappel
    assert expiration.run(apply=True, today=fin - datetime.timedelta(days=19), send=send, delete=delete) == []
    assert [a.days for a in expiration.run(apply=True, today=fin - datetime.timedelta(days=3),
                                           send=send, delete=delete)] == [7]
    # Sans --appliquer : rien n'est fait
    expiration.run(apply=False, today=fin + datetime.timedelta(days=1), send=send, delete=delete)
    assert not deleted
    expiration.run(apply=True, today=fin + datetime.timedelta(days=1), send=send, delete=delete)
    assert deleted == [site] and "supprimé" in sent[-1][1]


def test_paid_sites_are_never_deleted(site):
    offre.set_formule(site, "payant", "2027-01-01")
    acts = expiration.due(today=datetime.date(2027, 6, 1))
    assert all(a.kind != "suppression" for a in acts)


def test_delete_site_removes_hosting(site):
    prov, _ = provisioner()
    expiration.delete_site(site, prov=prov)
    names = prov.ispc.names()
    assert {"sites_database_delete", "sites_database_user_delete", "sites_web_domain_delete"} <= set(names)
    assert prov.cf.deleted == ["s.youpii.africa"]
    assert offre.read(site)["formule"] == "supprime"
    assert not (parcours.store(site).dir / "en_ligne.json").exists()
    assert comptes.find("ama@exemple.bj")["sites"] == []
    # Données Youpi effacées avec le site (politique de confidentialité), trace gardée.
    assert [p.name for p in parcours.store(site).dir.iterdir()] == ["offre.json"]


def test_expired_pro_is_suspended_then_deleted_after_a_year(site, monkeypatch):
    monkeypatch.setattr(config, "PRO_GRACE_JOURS", 0)
    monkeypatch.setattr(config, "PRO_SUPPRESSION_JOURS", 365)
    monkeypatch.setattr(config, "RAPPELS_JOURS", [30, 7, 1])
    offre.set_formule(site, "payant", "2027-01-01")
    offre.update(site, mail_domain_id=55, emails={"contact@atelier.com": 77}, domaine="atelier.com")
    fin = datetime.date(2027, 1, 1)
    sent, deleted = [], []

    def send(to, subject, body):
        sent.append((to, subject, body))

    prov, _ = provisioner()
    suspend = lambda s: expiration.suspend_site(s, prov=prov)  # noqa: E731
    run = lambda d: expiration.run(apply=True, today=d, send=send, delete=deleted.append, suspend=suspend)  # noqa: E731
    assert [a.kind for a in run(fin)] == ["rappel_pro"]  # dernier jour payé : rappel, pas de suspension
    assert [a.kind for a in run(fin + datetime.timedelta(days=1))] == ["suspension"]
    updates = [p for m, p in prov.ispc.calls if m.endswith("_update")]
    assert [u["params"]["active"] for u in updates] == ["n", "n"]  # site web et messagerie
    assert "suspendu" in sent[-1][2] and "2028-01-01" in sent[-1][2]
    assert offre.read(site)["suspendu_le"] and not offre.chat_editable(site) and pro.mail_domain(site) == ""
    assert run(fin + datetime.timedelta(days=2)) == []
    assert [a.kind for a in run(fin + datetime.timedelta(days=340))] == ["rappel_suppression_pro"]
    assert run(fin + datetime.timedelta(days=341)) == []
    assert [a.kind for a in run(fin + datetime.timedelta(days=365))] == ["suppression_pro"]
    assert deleted == [site]

    # Renouvellement avant la suppression : tout est réactivé.
    prov2, _ = provisioner()
    assert expiration.resume_if_suspended(site, prov=prov2)
    assert [p["params"]["active"] for m, p in prov2.ispc.calls if m.endswith("_update")] == ["y", "y"]
    assert not offre.read(site)["suspendu_le"]


def test_deleting_a_pro_site_removes_mailboxes_and_mail_domain(site):
    offre.set_formule(site, "payant", "2027-01-01")
    offre.update(site, mail_domain_id=55, emails={"contact@atelier.com": 77}, ancien_domaine="s.youpii.africa")
    prov, _ = provisioner()
    expiration.delete_site(site, prov=prov)
    calls = prov.ispc.calls
    assert ("mail_user_delete", {"primary_id": 77}) in calls and ("mail_domain_delete", {"primary_id": 55}) in calls


def test_pro_renewal_extends_from_current_end(site):
    first = offre.set_formule(site, "payant")["fin"]
    second = offre.set_formule(site, "payant")["fin"]
    assert second > first


def test_domain_of_another_client_is_refused(site, plan):
    offre.set_formule(site, "payant")
    parcours.store("autre").save(plan)
    offre.update("autre", formule="payant", domaine="atelier.com")
    with pytest.raises(ProvisionError, match="déjà attribué"):
        pro.activate(site, "atelier.com", prov=provisioner(FakeZone())[0])
    prov, shell = provisioner(FakeZone())
    prov.ispc.taken = {"boutique.com": 99}
    with pytest.raises(ProvisionError, match="autre client"):
        pro.activate(site, "boutique.com", prov=prov)
    assert "sites_web_domain_update" not in prov.ispc.names() and not shell.commands


def test_activate_strict_ssl_uses_origin_certificate(site, monkeypatch):
    monkeypatch.setattr(config, "SSL_MODE", "strict")
    offre.set_formule(site, "payant")
    zone = FakeZone()
    prov, shell = provisioner(zone)
    pro.activate(site, "atelier.com", prov=prov)
    update = dict(prov.ispc.calls)["sites_web_domain_update"]["params"]
    assert update["ssl_cert"] == "CERT-PEM" and update["ssl_letsencrypt"] == "n"
    assert ("CERT", ("atelier.com", "*.atelier.com")) in zone.records
    assert ("SSL", "atelier.com", "strict") in zone.records


def test_separate_mail_server(site):
    from youpii.provision import ProvisionConfig

    cfg = ProvisionConfig.from_env({**ENV, "YOUPII_ISPC_SERVER_ID": "1", "YOUPII_ISPC_MAIL_SERVER_ID": "3"})
    assert cfg.mail_server_id == 3 and cfg.ispc_server_id == 1
    assert pro.mailbox_params(cfg, "contact@atelier.com", "pw", "Contact")["server_id"] == 3
    assert ProvisionConfig.from_env(ENV).mail_server_id == ProvisionConfig.from_env(ENV).ispc_server_id


def test_paid_year_starts_today_when_leaving_free_period(tmp_path, monkeypatch):
    import datetime
    from youpii import config, offre
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    (tmp_path / "s1").mkdir()
    offre.record_free("s1")  # gratuit jusque dans 12 mois
    data = offre.set_formule("s1", "payant")
    expected = offre._plus_months(datetime.date.today(), config.PRO_MOIS).isoformat()
    assert data["fin"] == expected
    # Renouvellement anticipé d'une offre payante : l'année s'ajoute à la fin en cours.
    data = offre.set_formule("s1", "payant")
    assert data["fin"] == offre._plus_months(datetime.date.fromisoformat(expected), config.PRO_MOIS).isoformat()


def test_expired_pro_is_no_longer_editable_with_the_chat(tmp_path, monkeypatch):
    from youpii import config, offre
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    monkeypatch.setattr(config, "PRO_GRACE_JOURS", 0)
    monkeypatch.setattr(offre, "is_online", lambda site_id: True)
    (tmp_path / "s2").mkdir()
    offre.set_formule("s2", "payant", "2020-01-01")
    assert not offre.chat_editable("s2")
    offre.set_formule("s2", "payant", "2999-01-01")
    assert offre.chat_editable("s2")
