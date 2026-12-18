"""Interface web : parcours complet avec un faux entretien et une génération simulée."""

import time

import pytest
from fastapi.testclient import TestClient

from youpii import config, parcours
from youpii.ai import Choice, InterviewTurn
from youpii.web.app import create_app


class FakeInterview:
    def __init__(self, brief):
        self.brief = brief
        self.turns = 0

    def send(self, text):
        self.turns += 1
        if self.turns == 1:
            return InterviewTurn(reply="Bonjour ! Comment s'appelle votre structure ?")
        if text == "choix":
            return InterviewTurn(reply="Quelles pages ?", choix=Choice("Quelles pages ?", ["Accueil", "Contact"], True))
        return InterviewTurn(reply="Merci, je crée votre site.", brief=self.brief)

    def to_state(self):
        return {"turns": self.turns}


def wait(client, sid):
    for _ in range(200):
        data = client.get(f"/api/sessions/{sid}").json()
        if not data["occupe"]:
            return data
        time.sleep(0.02)
    raise AssertionError("toujours occupé")


@pytest.fixture
def web(tmp_path, monkeypatch, brief, plan):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    monkeypatch.delenv("YOUPII_WEB_CODE", raising=False)
    monkeypatch.delenv("YOUPII_ISPC_URL", raising=False)
    monkeypatch.setenv("YOUPII_VERIFIER_DNS", "0")
    from youpii import ai

    monkeypatch.setattr(ai, "classify_request", lambda text, offer, client=None: ai.Intent(
        intention="modification", reponse=""))

    def fake_generate(b, site_id, progress):
        progress("J'écris les textes et je compose vos pages...")
        return parcours.store(site_id).save(plan), plan

    def fake_edit(site_id, request, progress):
        edited = plan.model_copy(deep=True)
        edited.nom = "Nom modifié"
        return parcours.store(site_id).save(edited), edited

    monkeypatch.setattr(parcours, "generate", fake_generate)
    monkeypatch.setattr(parcours, "edit", fake_edit)
    return TestClient(create_app(interview_factory=lambda: FakeInterview(brief)))


def test_home_page(web):
    r = web.get("/")
    assert r.status_code == 200 and "Youpi" in r.text
    cfg = web.get("/api/config").json()
    assert {k: cfg[k] for k in ("code_requis", "mise_en_ligne_possible", "anti_robot")} == {
        "code_requis": False, "mise_en_ligne_possible": False, "anti_robot": ""}
    assert cfg["offre"]["prix"] and cfg["offre"]["mois"] == 12
    assert web.get("/privacy").status_code == 200


def test_full_conversation(web, brief):
    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    data = wait(web, sid)
    assert data["messages"][0]["texte"].startswith("Bonjour")
    assert data["etat"] == "entretien"

    web.post(f"/api/sessions/{sid}/messages", json={"texte": brief.nom})
    data = wait(web, sid)
    roles = [m["role"] for m in data["messages"]]
    assert roles == ["youpii", "client", "youpii", "etape", "youpii"]
    assert data["etat"] == "apercu" and data["version"] == 1 and data["messages"][-1]["apercu"]
    assert data["site"]

    # L'aperçu est servi avec des liens internes vers les autres pages de l'aperçu
    page = web.get(f"/apercu/{sid}/accueil")
    assert page.status_code == 200 and f'href="/apercu/{sid}/' in page.text
    assert web.get(f"/apercu/{sid}/inexistante").status_code == 404

    # Correction puis retour en arrière
    web.post(f"/api/sessions/{sid}/messages", json={"texte": "Changez le nom"})
    assert wait(web, sid)["version"] == 2
    assert "Nom modifié" in web.get(f"/apercu/{sid}/accueil").text
    web.post(f"/api/sessions/{sid}/annuler")
    assert wait(web, sid)["version"] == 3

    # Seuls les nouveaux messages sont renvoyés
    n = len(data["messages"])
    assert web.get(f"/api/sessions/{sid}?apres={n}").json()["messages"][0]["n"] == n

    # Mise en ligne refusée tant que le serveur n'est pas configuré
    assert web.post(f"/api/sessions/{sid}/mettre-en-ligne").status_code == 503


def test_go_online(web_comptes, mails, brief, monkeypatch):
    web = web_comptes
    monkeypatch.setattr(parcours, "online_ready", lambda: True)

    def fake_online(site_id, progress, **k):
        progress("Sous-domaine sur Cloudflare...")
        return parcours.OnlineResult("https://studio.youpii.africa", 1, "admin-x", "pw", parcours.store(site_id).dir)

    monkeypatch.setattr(parcours, "go_online", fake_online)
    sid = new_client_site(web, brief)
    publish(web, sid)
    data = verify(web, sid, mails)
    assert data["etat"] == "en_ligne" and data["en_ligne"]["gratuit_jusqu"]
    assert data["en_ligne"]["url"] == "https://studio.youpii.africa"
    assert web.post(f"/api/sessions/{sid}/messages", json={"texte": "encore"}).status_code == 400


def test_errors_are_shown_to_the_client(web, monkeypatch):
    def broken(*a, **k):
        raise ValueError("service indisponible")

    monkeypatch.setattr(parcours, "generate", broken)
    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web, sid)
    web.post(f"/api/sessions/{sid}/messages", json={"texte": "go"})
    data = wait(web, sid)
    # Message clair, sans détail technique
    assert data["messages"][-1]["role"] == "erreur" and "service indisponible" not in data["messages"][-1]["texte"]


def test_access_code(tmp_path, monkeypatch, brief):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    monkeypatch.setenv("YOUPII_WEB_CODE", "lagune")
    web = TestClient(create_app(interview_factory=lambda: FakeInterview(brief)))
    assert web.get("/api/config").json()["code_requis"] is True
    assert web.post("/api/sessions", json={"confidentialite": True, "code": "faux"}).status_code == 403
    assert web.post("/api/sessions", json={"confidentialite": True, "code": "lagune"}).status_code == 200


def test_unknown_session_and_media_paths(web):
    assert web.get("/api/sessions/nope").status_code == 404
    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web, sid)
    assert web.get(f"/apercu/{sid}/medias/..%2Fbrief.json").status_code == 404


def test_site_ids_do_not_collide(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    assert parcours.reserve_site_id("Studio Lagune") == "studio-lagune"
    assert parcours.reserve_site_id("Studio Lagune") == "studio-lagune-2"


def test_choice_question_is_sent_to_the_page(web):
    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web, sid)
    web.post(f"/api/sessions/{sid}/messages", json={"texte": "choix"})
    msg = wait(web, sid)["messages"][-1]
    assert msg["choix"] == {"options": ["Accueil", "Contact"], "multiple": True, "autre": True}


# --- Comptes : vérification par code envoyé par e-mail ---------------------------------------

@pytest.fixture
def mails():
    return []


@pytest.fixture
def web_comptes(web, mails, brief, tmp_path, monkeypatch):
    monkeypatch.setenv("YOUPII_COMPTES", str(tmp_path / "comptes.json"))
    return TestClient(create_app(interview_factory=lambda: FakeInterview(brief),
                                 send_code=lambda email, code: mails.append((email, code))))


def publish(client, sid):
    """Bouton « Mettre en ligne » puis validation du récapitulatif (adresse, offre gratuite)."""
    from youpii import langues

    assert client.post(f"/api/sessions/{sid}/mettre-en-ligne").status_code == 200
    data = wait(client, sid)
    assert data["etat"] == "publication" and data["messages"][-1]["choix"]
    client.post(f"/api/sessions/{sid}/messages", json={"texte": langues.CHAT["fr"]["btn_publier"]})
    return wait(client, sid)


def say(client, sid, texte):
    client.post(f"/api/sessions/{sid}/messages", json={"texte": texte})
    return wait(client, sid)


def new_client_site(client, brief):
    """Nouveau client (sans compte) : entretien puis génération, brief enregistré."""
    from youpii.web import app as webapp

    sid = client.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(client, sid)
    say(client, sid, webapp.NON)
    data = say(client, sid, "go")
    (parcours.store(data["site"]).dir / "brief.json").write_text(brief.model_dump_json(), encoding="utf-8")
    return sid


def verify(client, sid, mails):
    """Saisit le code reçu par e-mail (vérification obligatoire avant publication)."""
    data = wait(client, sid)
    assert data["etat"] == "verification"
    return say(client, sid, mails[-1][1])


def test_new_client_skips_account_and_gets_one_when_online(web_comptes, mails, brief, monkeypatch, plan):
    from youpii import comptes
    from youpii.web import app as webapp

    sid = web_comptes.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    data = wait(web_comptes, sid)
    assert data["etat"] == "compte" and data["messages"][0]["choix"]["options"] == [webapp.OUI, webapp.NON]
    data = say(web_comptes, sid, webapp.NON)
    assert data["etat"] == "entretien" and data["messages"][-1]["texte"].startswith("Bonjour !")

    # Mise en ligne : le site est rangé dans le compte de l'e-mail du brief
    monkeypatch.setattr(parcours, "online_ready", lambda: True)
    monkeypatch.setattr(parcours, "go_online", lambda site_id, progress, **k: parcours.OnlineResult(
        "https://x.ktekhosting.com", 1, "a", "p", parcours.store(site_id).dir))
    data = say(web_comptes, sid, "go")
    (parcours.store(data["site"]).dir / "brief.json").write_text(brief.model_dump_json(), encoding="utf-8")
    data = publish(web_comptes, sid)
    # Vérification obligatoire de l'e-mail donné pendant l'entretien, même sans compte
    email = brief.coordonnees.email.lower()
    assert data["etat"] == "verification" and mails[-1][0] == email
    options = data["messages"][-1]["choix"]["options"]
    assert webapp.SANS_COMPTE not in options  # impossible de passer l'étape
    assert comptes.find(email) is None
    data = say(web_comptes, sid, "000000" if mails[-1][1] != "000000" else "111111")
    assert data["etat"] == "verification" and "ne correspond pas" in data["messages"][-1]["texte"]
    assert web_comptes.post(f"/api/sessions/{sid}/mettre-en-ligne").status_code == 400
    data = say(web_comptes, sid, mails[-1][1])
    assert data["etat"] == "en_ligne" and data["compte"] == email
    assert comptes.find(email)["sites"] == [data["site"]]


def test_verification_asks_for_email_when_interview_had_none(web_comptes, mails, brief, monkeypatch):
    from youpii import comptes
    from youpii.web import app as webapp

    monkeypatch.setattr(parcours, "online_ready", lambda: True)
    monkeypatch.setattr(parcours, "go_online", lambda site_id, progress, **k: parcours.OnlineResult(
        "https://x.ktekhosting.com", 1, "a", "p", parcours.store(site_id).dir))
    sid = web_comptes.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web_comptes, sid)
    say(web_comptes, sid, webapp.NON)
    data = say(web_comptes, sid, "go")
    no_email = brief.model_copy(deep=True)
    no_email.coordonnees.email = ""
    (parcours.store(data["site"]).dir / "brief.json").write_text(no_email.model_dump_json(), encoding="utf-8")
    data = publish(web_comptes, sid)
    assert data["etat"] == "verification" and not mails
    data = say(web_comptes, sid, "nouveau@exemple.bj")
    assert mails[-1][0] == "nouveau@exemple.bj"
    data = say(web_comptes, sid, webapp.AUTRE_EMAIL)
    data = say(web_comptes, sid, "autre@exemple.bj")
    data = say(web_comptes, sid, mails[-1][1])
    assert data["etat"] == "en_ligne" and comptes.find("autre@exemple.bj")["sites"] == [data["site"]]
    assert comptes.find("nouveau@exemple.bj") is None
    # Le site publié compte dans le quota de sites gratuits de ce compte.
    assert comptes.free_sites_used("autre@exemple.bj") == [data["site"]]


def test_returning_client_verifies_code_then_edits_site(web_comptes, mails, plan, brief):
    from youpii import comptes
    from youpii.web import app as webapp

    parcours.store("studio").save(plan)
    (parcours.store("studio").dir / "brief.json").write_text(brief.model_dump_json(), encoding="utf-8")
    comptes.add_site("ama@exemple.bj", "studio")

    sid = web_comptes.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web_comptes, sid)
    say(web_comptes, sid, webapp.OUI)
    data = say(web_comptes, sid, "pas-une-adresse")
    assert "pas valide" in data["messages"][-1]["texte"]
    data = say(web_comptes, sid, " Ama@Exemple.bj ")
    assert mails and mails[-1][0] == "ama@exemple.bj"
    code = mails[-1][1]
    assert code not in str(data)  # le code n'apparaît jamais dans la conversation

    wrong = "000000" if code != "000000" else "111111"
    data = say(web_comptes, sid, wrong)
    assert "ne correspond pas" in data["messages"][-1]["texte"] and not data["compte"]
    data = say(web_comptes, sid, code)
    assert data["compte"] == "ama@exemple.bj"
    options = data["messages"][-1]["choix"]["options"]
    assert options == [f"Modifier {brief.nom}", webapp.NOUVEAU_SITE]

    data = say(web_comptes, sid, options[0])
    assert data["etat"] == "apercu" and data["site"] == "studio" and data["version"] == 1
    assert web_comptes.get(f"/apercu/{sid}/accueil").status_code == 200
    assert say(web_comptes, sid, "Changez le nom")["version"] == 2


def test_unknown_email_gets_same_answer_and_no_mail(web_comptes, mails):
    from youpii.web import app as webapp

    sid = web_comptes.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web_comptes, sid)
    say(web_comptes, sid, webapp.OUI)
    data = say(web_comptes, sid, "inconnu@exemple.bj")
    assert not mails and "Si un compte existe" in data["messages"][-1]["texte"]
    data = say(web_comptes, sid, "123456")
    assert "ne correspond pas" in data["messages"][-1]["texte"]
    data = say(web_comptes, sid, webapp.SANS_COMPTE)
    assert data["etat"] == "entretien" and not data["compte"]


def test_code_attempts_and_sending_are_limited(web_comptes, mails):
    from youpii import comptes
    from youpii.web import app as webapp

    comptes.add_site("ama@exemple.bj", "studio")
    sid = web_comptes.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web_comptes, sid)
    say(web_comptes, sid, webapp.OUI)
    say(web_comptes, sid, "ama@exemple.bj")
    code = mails[-1][1]
    for _ in range(comptes.MAX_TRIES):
        say(web_comptes, sid, "999999" if code != "999999" else "888888")
    data = say(web_comptes, sid, code)  # même le bon code est refusé après trop d'essais
    assert "plus valable" in data["messages"][-1]["texte"] and not data["compte"]
    say(web_comptes, sid, webapp.RENVOYER)
    data = say(web_comptes, sid, webapp.RENVOYER)
    assert len(mails) == comptes.MAX_CODES_PER_HOUR
    say(web_comptes, sid, webapp.RENVOYER)
    data = wait(web_comptes, sid)
    assert "Trop de codes" in data["messages"][-1]["texte"] and len(mails) == comptes.MAX_CODES_PER_HOUR


def test_code_email_goes_through_smtp(monkeypatch):
    from youpii import comptes

    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            sent.append(("starttls",))

        def login(self, user, password):
            sent.append(("login", user))

        def send_message(self, msg):
            sent.append(("send", msg["To"], msg["Subject"], msg.get_content()))

    monkeypatch.setattr(comptes.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setenv("YOUPII_SMTP_HOST", "mail.exemple.bj")
    monkeypatch.setenv("YOUPII_SMTP_FROM", "Youpi <no-reply@exemple.bj>")
    monkeypatch.setenv("YOUPII_SMTP_USER", "u")
    monkeypatch.delenv("YOUPII_SMTP_TLS", raising=False)
    monkeypatch.delenv("YOUPII_SMTP_PORT", raising=False)
    assert comptes.mail_ready()
    comptes.send_code_email("ama@exemple.bj", "123456")
    assert sent[0] == ("connect", "mail.exemple.bj", 587) and sent[1] == ("starttls",)
    assert sent[-1][1] == "ama@exemple.bj" and "123456" in sent[-1][2] and "123456" in sent[-1][3]


def test_verified_account_new_site_goes_to_same_ispconfig_client(web_comptes, mails, plan, brief, monkeypatch):
    import json

    from youpii import comptes
    from youpii.web import app as webapp

    parcours.store("premier").save(plan)
    (parcours.store("premier").dir / "en_ligne.json").write_text(json.dumps(
        {"url": "https://premier.ktekhosting.com", "ispc_username": "premier", "etapes": ["dns", "client"]}))
    comptes.add_site("ama@exemple.bj", "premier")
    seen = {}

    def fake_online(site_id, progress, client_ispc="", **k):
        seen["client_ispc"] = client_ispc
        return parcours.OnlineResult("https://deux.ktekhosting.com", 1, "a", "p",
                                     parcours.store(site_id).dir, client_ispc or "nouveau")

    monkeypatch.setattr(parcours, "online_ready", lambda: True)
    monkeypatch.setattr(parcours, "go_online", fake_online)
    sid = web_comptes.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web_comptes, sid)
    say(web_comptes, sid, webapp.OUI)
    say(web_comptes, sid, "ama@exemple.bj")
    say(web_comptes, sid, mails[-1][1])
    say(web_comptes, sid, webapp.NOUVEAU_SITE)
    data = say(web_comptes, sid, "go")
    publish(web_comptes, sid)
    assert seen["client_ispc"] == "premier"
    account = comptes.find("ama@exemple.bj")
    assert account["sites"] == ["premier", data["site"]] and account["ispc"] == "premier"


def test_robots_are_blocked_at_start(tmp_path, monkeypatch, brief):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    monkeypatch.delenv("YOUPII_WEB_CODE", raising=False)
    monkeypatch.setenv("YOUPII_TURNSTILE_SITE", "0xSITE")
    monkeypatch.setenv("YOUPII_TURNSTILE_SECRET", "0xSECRET")
    checks = []

    def check(secret, token, ip):
        checks.append((secret, token, ip))
        return token == "humain"

    web = TestClient(create_app(interview_factory=lambda: FakeInterview(brief), check_robot=check))
    assert web.get("/api/config").json()["anti_robot"] == "0xSITE"
    r = web.post("/api/sessions", json={"confidentialite": True})
    assert r.status_code == 403 and "anti-robot" in r.json()["detail"]
    assert web.post("/api/sessions", json={"confidentialite": True, "robot": "robot"}).status_code == 403
    assert web.post("/api/sessions", json={"confidentialite": True, "robot": "humain"}).status_code == 200
    assert checks[-1] == ("0xSECRET", "humain", "testclient")


def test_conversations_per_ip_are_limited(tmp_path, monkeypatch, brief):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    monkeypatch.delenv("YOUPII_WEB_CODE", raising=False)
    monkeypatch.delenv("YOUPII_TURNSTILE_SECRET", raising=False)
    monkeypatch.setattr(config, "CONVERSATIONS_PAR_HEURE", 2)
    web = TestClient(create_app(interview_factory=lambda: FakeInterview(brief)))
    assert [web.post("/api/sessions", json={"confidentialite": True}).status_code for _ in range(3)] == [200, 200, 429]


def test_turnstile_check_calls_cloudflare(monkeypatch):
    import httpx

    from youpii.web import app as webapp

    sent = {}

    def fake_post(url, data, timeout):
        sent.update(url=url, **data)
        return httpx.Response(200, json={"success": data["response"] == "ok"})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert webapp.turnstile_check("s", "ok", "1.2.3.4") and sent["remoteip"] == "1.2.3.4"
    assert sent["url"] == webapp.TURNSTILE_VERIFY
    assert not webapp.turnstile_check("s", "faux", "1.2.3.4")
    assert not webapp.turnstile_check("s", "", "1.2.3.4")


# --- Langues -------------------------------------------------------------------------------

def test_chat_speaks_the_browser_language(web_comptes, brief):
    from youpii import langues

    sid = web_comptes.post("/api/sessions", json={"confidentialite": True, "langue": "pt-PT"}).json()["id"]
    data = wait(web_comptes, sid)
    assert data["langue"] == "pt" and data["messages"][0]["texte"] == langues.CHAT["pt"]["compte_question"]
    assert data["messages"][0]["choix"]["options"][0] == langues.CHAT["pt"]["oui"]
    # Les boutons sont reconnus dans la langue de la conversation
    data = say(web_comptes, sid, langues.CHAT["pt"]["oui"])
    assert data["messages"][-1]["texte"] == langues.CHAT["pt"]["quel_email"]
    # Le client peut changer de langue en cours de route
    assert web_comptes.post(f"/api/sessions/{sid}/langue", json={"langue": "en"}).status_code == 200
    data = say(web_comptes, sid, "pas-une-adresse")
    assert data["messages"][-1]["texte"] == langues.CHAT["en"]["email_invalide"]


def test_unknown_language_falls_back_to_french(web):
    sid = web.post("/api/sessions", json={"confidentialite": True, "langue": "xx"}).json()["id"]
    assert wait(web, sid)["langue"] == "fr"


def test_conversation_follows_the_site_language_after_interview(web, brief, monkeypatch):
    english = brief.model_copy(update={"langue": "en"})
    web2 = TestClient(create_app(interview_factory=lambda: FakeInterview(english)))
    sid = web2.post("/api/sessions", json={"confidentialite": True, "langue": "fr"}).json()["id"]
    wait(web2, sid)
    data = say(web2, sid, "go")
    assert data["langue"] == "en" and data["messages"][-1]["texte"].startswith("Here is your website")
    assert data["messages"][-2] == {**data["messages"][-2], "role": "etape",
                                    "texte": "I'm writing the texts and laying out your pages..."}


# --- Politique de confidentialité ----------------------------------------------------------

def test_privacy_policy_must_be_accepted(web):
    r = web.post("/api/sessions", json={"langue": "en"})
    assert r.status_code == 400 and "privacy policy" in r.json()["detail"]


def test_privacy_policy_page_in_each_language(web):
    titles = {"fr": "Politique de confidentialité", "en": "Privacy policy", "pt": "Política de privacidade",
              "pt-BR": "Política de privacidade", "de": "Politique de confidentialité"}
    for lang, title in titles.items():
        page = web.get(f"/confidentialite?langue={lang}")
        assert page.status_code == 200 and f"<h1>{title}</h1>" in page.text
        assert "Anthropic" in page.text and 'href="mailto:contact@ktekdesign.com"' in page.text
    assert "você" in web.get("/confidentialite?langue=pt-BR").text


def test_consent_is_recorded_with_the_site(web):
    import json

    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web, sid)
    data = say(web, sid, "go")
    consent = json.loads((parcours.store(data["site"]).dir / "consentement.json").read_text())
    assert consent["version"] and consent["date"]


def test_publication_lets_client_choose_a_free_address(web_comptes, mails, brief, monkeypatch, plan):
    web = web_comptes
    import json

    from youpii import langues

    monkeypatch.setenv("YOUPII_DOMAINE", "ktekhosting.com")
    monkeypatch.setattr(parcours, "online_ready", lambda: True)
    seen = {}

    def fake_online(site_id, progress, sous_domaine=None, **k):
        seen["sous_domaine"] = sous_domaine
        return parcours.OnlineResult(f"https://{sous_domaine}.ktekhosting.com", 1, "a", "p", parcours.store(site_id).dir)

    monkeypatch.setattr(parcours, "go_online", fake_online)
    # Une autre boutique occupe déjà « atelier »
    parcours.store("autre").save(plan)
    (parcours.store("autre").dir / "en_ligne.json").write_text(json.dumps({"domain": "atelier.ktekhosting.com"}))

    sid = new_client_site(web, brief)
    web.post(f"/api/sessions/{sid}/mettre-en-ligne")
    data = wait(web, sid)
    recap = data["messages"][-1]
    assert "ktekhosting.com" in recap["texte"] and "30 000 FCFA" in recap["texte"]
    data = say(web, sid, langues.CHAT["fr"]["btn_autre_adresse"])
    assert data["etat"] == "publication"
    data = say(web, sid, "Atelier")
    options = data["messages"][-1]["choix"]["options"]
    assert options and all(o.endswith(".ktekhosting.com") and not o.startswith("atelier.") for o in options)
    data = say(web, sid, options[0])
    assert options[0] in data["messages"][-1]["texte"]
    say(web, sid, langues.CHAT["fr"]["btn_publier"])
    data = verify(web, sid, mails)
    assert data["etat"] == "en_ligne" and seen["sous_domaine"] == options[0].split(".")[0]


def test_questions_are_answered_without_new_version(web, monkeypatch):
    from youpii import ai

    monkeypatch.setattr(ai, "classify_request", lambda text, offer, client=None: ai.Intent(
        intention="prix", reponse="Gratuit 1 an, puis 30 000 FCFA/an."))
    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web, sid)
    say(web, sid, "go")
    data = say(web, sid, "C'est combien ?")
    assert data["version"] == 1 and data["messages"][-1]["texte"].startswith("Gratuit 1 an")


def test_publication_intent_opens_the_recap(web, monkeypatch):
    from youpii import ai

    monkeypatch.setattr(parcours, "online_ready", lambda: True)
    monkeypatch.setattr(ai, "classify_request", lambda text, offer, client=None: ai.Intent(
        intention="publication", reponse=""))
    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web, sid)
    say(web, sid, "go")
    data = say(web, sid, "je veux publier mon site")
    assert data["etat"] == "publication" and data["version"] == 1


def test_unchanged_edit_creates_no_version(web, monkeypatch):
    monkeypatch.setattr(parcours, "edit", lambda site_id, request, progress: parcours.store(site_id).latest())
    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web, sid)
    say(web, sid, "go")
    data = say(web, sid, "rien")
    assert data["version"] == 1 and not data["messages"][-1].get("apercu")


def test_free_period_is_recorded_once(tmp_path, monkeypatch, plan):
    from youpii.web import app as webapp

    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    parcours.store("s").save(plan)
    fin = webapp.record_free_period("s")
    assert fin == webapp.record_free_period("s") and len(fin) == 10


def test_edit_without_change_keeps_version(tmp_path, monkeypatch, plan):
    from youpii import ai

    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    parcours.store("s").save(plan)
    monkeypatch.setattr(ai, "edit_plan", lambda current, request, *a, **k: current.model_copy(deep=True))
    version, _ = parcours.edit("s", "rien", progress=lambda m: None)
    assert version == 1 and len(list(parcours.store("s").dir.glob("v*.json"))) <= 1


def test_free_online_site_is_edited_in_wordpress_unless_pro(web_comptes, mails, plan, brief):
    import json

    from youpii import comptes, langues, offre
    from youpii.web import app as webapp

    parcours.store("studio").save(plan)
    (parcours.store("studio").dir / "brief.json").write_text(brief.model_dump_json(), encoding="utf-8")
    (parcours.store("studio").dir / "en_ligne.json").write_text(json.dumps(
        {"url": "https://studio.ktekhosting.com", "etapes": ["dns", "client", "wordpress"]}))
    offre.record_free("studio")
    comptes.add_site("ama@exemple.bj", "studio")
    assert not offre.chat_editable("studio")

    sid = web_comptes.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web_comptes, sid)
    say(web_comptes, sid, webapp.OUI)
    say(web_comptes, sid, "ama@exemple.bj")
    data = say(web_comptes, sid, mails[-1][1])
    data = say(web_comptes, sid, data["messages"][-1]["choix"]["options"][0])
    last = data["messages"][-1]
    assert data["etat"] == "compte" and "studio.ktekhosting.com/wp-admin/" in last["texte"]
    pro = langues.CHAT["fr"]["btn_offre_pro"]
    assert last["choix"]["options"][0] == pro
    data = say(web_comptes, sid, pro)
    assert "Offre Pro" in data["messages"][-1]["texte"] and data["etat"] == "compte"

    # Paiement reçu : le site redevient modifiable avec le chat
    offre.set_formule("studio", "payant")
    assert offre.chat_editable("studio") and offre.read("studio")["formule"] == "payant"
    data = say(web_comptes, sid, f"Modifier {brief.nom} (studio.ktekhosting.com)")
    assert data["etat"] == "apercu" and data["site"] == "studio"


def test_offre_cli(tmp_path, monkeypatch, plan, capsys):
    from youpii import cli, offre

    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    parcours.store("s").save(plan)
    cli.main(["offre", "s", "payant", "--fin", "2027-12-31"])
    assert offre.read("s")["fin"] == "2027-12-31" and "payant" in capsys.readouterr().out


def test_pro_client_manages_emails_in_chat(web_comptes, mails, plan, brief, monkeypatch):
    import json

    from youpii import comptes, langues, offre, pro

    parcours.store("studio").save(plan)
    (parcours.store("studio").dir / "brief.json").write_text(brief.model_dump_json(), encoding="utf-8")
    (parcours.store("studio").dir / "en_ligne.json").write_text(json.dumps(
        {"url": "https://atelier.com", "etapes": ["wordpress"]}))
    offre.set_formule("studio", "payant")
    offre.update("studio", domaine="atelier.com", mail_domain_id=9)
    comptes.add_site("ama@exemple.bj", "studio")
    boxes = {}

    def create(site_id, local, **k):
        if local == "x y":
            raise pro.MailboxError("invalide")
        boxes[f"{local}@atelier.com"] = 1
        offre.update(site_id, emails=dict(boxes))
        return f"{local}@atelier.com", "MotDePasse123"

    def delete(site_id, email, **k):
        boxes.pop(email)
        offre.update(site_id, emails=dict(boxes))

    monkeypatch.setattr(pro, "create_mailbox", create)
    monkeypatch.setattr(pro, "delete_mailbox", delete)
    monkeypatch.setattr(pro, "reset_mailbox_password", lambda site_id, email, **k: "Nouveau456")
    fr = langues.CHAT["fr"]

    sid = web_comptes.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web_comptes, sid)
    say(web_comptes, sid, fr["oui"])
    say(web_comptes, sid, "ama@exemple.bj")
    data = say(web_comptes, sid, mails[-1][1])
    data = say(web_comptes, sid, data["messages"][-1]["choix"]["options"][0])
    assert data["etat"] == "apercu" and fr["btn_emails"] in data["messages"][-1]["choix"]["options"]
    data = say(web_comptes, sid, fr["btn_emails"])
    assert data["etat"] == "emails" and "0/5" in data["messages"][-1]["texte"]
    say(web_comptes, sid, fr["btn_email_creer"])
    data = say(web_comptes, sid, "x y")
    assert "pas valide" in data["messages"][-1]["texte"]
    data = say(web_comptes, sid, "contact")
    assert any("MotDePasse123" in m["texte"] for m in data["messages"]) and "1/5" in data["messages"][-1]["texte"]
    say(web_comptes, sid, fr["btn_email_mdp"])
    data = say(web_comptes, sid, "contact@atelier.com")
    assert any("Nouveau456" in m["texte"] for m in data["messages"])
    say(web_comptes, sid, fr["btn_email_suppr"])
    say(web_comptes, sid, "contact@atelier.com")
    data = say(web_comptes, sid, fr["oui"])
    assert not boxes and "0/5" in data["messages"][-1]["texte"]
    data = say(web_comptes, sid, fr["btn_retour_site"])
    assert data["etat"] == "apercu"


def test_free_site_asking_for_emails_gets_pro_offer(web, monkeypatch):
    from youpii import ai

    monkeypatch.setattr(ai, "classify_request", lambda text, offer, client=None: ai.Intent(
        intention="emails", reponse=""))
    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web, sid)
    say(web, sid, "go")
    data = say(web, sid, "je veux une adresse e-mail")
    assert data["etat"] == "apercu" and "Offre Pro" in data["messages"][-1]["texte"]


def test_failed_publication_retries_alerts_and_keeps_address(web_comptes, mails, brief, monkeypatch):
    web = web_comptes
    import json

    from youpii import langues
    from youpii.web import app as webapp

    monkeypatch.setattr(config, "REESSAI_SECONDES", 0)
    monkeypatch.setenv("YOUPII_DOMAINE", "ktekhosting.com")
    monkeypatch.setattr(parcours, "online_ready", lambda: True)
    alerts, calls = [], []
    monkeypatch.setattr(webapp, "alert_owner", lambda subject, body: alerts.append(body))

    def broken(site_id, progress, sous_domaine=None, **k):
        calls.append(sous_domaine)
        (parcours.store(site_id).dir / "en_ligne.json").write_text(json.dumps(
            {"domain": f"{sous_domaine}.ktekhosting.com", "etapes": ["dns", "client"]}))
        raise FileNotFoundError("/opt/youpii/donnees/ssh/known_hosts")

    monkeypatch.setattr(parcours, "go_online", broken)
    sid = new_client_site(web, brief)
    publish(web, sid)
    data = verify(web, sid, mails)
    texts = " ".join(m["texte"] for m in data["messages"])
    assert len(calls) == 2 and alerts and "known_hosts" in alerts[0]
    assert "known_hosts" not in texts and data["etat"] == "apercu"
    # Nouvel essai : même adresse, pas de choix d'une autre
    web.post(f"/api/sessions/{sid}/mettre-en-ligne")
    data = wait(web, sid)
    recap = data["messages"][-1]
    assert f"{calls[0]}.ktekhosting.com" in recap["texte"]
    assert recap["choix"]["options"] == [langues.CHAT["fr"]["btn_publier"]]


def test_verification_code_is_masked_in_history(web_comptes, mails, plan, brief):
    from youpii import comptes
    from youpii.web import app as webapp

    parcours.store("studio").save(plan)
    comptes.add_site("ama@exemple.bj", "studio")
    sid = web_comptes.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web_comptes, sid)
    say(web_comptes, sid, webapp.OUI)
    say(web_comptes, sid, "ama@exemple.bj")
    code = mails[-1][1]
    data = say(web_comptes, sid, code)
    assert data["compte"] == "ama@exemple.bj"
    assert code not in str(web_comptes.get(f"/api/sessions/{sid}").json())


def test_publication_refused_without_email_sending(web, brief, monkeypatch):
    """Sans envoi d'e-mails configuré, aucune vérification possible : aucune publication."""
    from youpii.web import app as webapp

    monkeypatch.setattr(parcours, "online_ready", lambda: True)
    called, alerts = [], []
    monkeypatch.setattr(parcours, "go_online", lambda *a, **k: called.append(1))
    monkeypatch.setattr(webapp, "alert_owner", lambda subject, body: alerts.append(subject))
    sid = web.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(web, sid)
    data = say(web, sid, "go")
    (parcours.store(data["site"]).dir / "brief.json").write_text(brief.model_dump_json(), encoding="utf-8")
    data = publish(web, sid)
    assert not called and alerts and data["etat"] == "apercu"
    assert "vérifier votre adresse" in data["messages"][-1]["texte"]


def test_unverified_email_from_go_online_restarts_verification(web_comptes, mails, brief, monkeypatch):
    monkeypatch.setattr(parcours, "online_ready", lambda: True)

    def refuse(*a, **k):
        raise parcours.UnverifiedEmail("non vérifiée")

    monkeypatch.setattr(parcours, "go_online", refuse)
    sid = new_client_site(web_comptes, brief)
    publish(web_comptes, sid)
    n = len(mails)
    data = say(web_comptes, sid, mails[-1][1])
    assert data["etat"] == "verification" and len(mails) == n + 1


def test_purge_endpoint_checks_signature_and_groups_requests(web, plan, monkeypatch, no_cloudflare_purge):
    import hashlib
    import hmac
    import time as _time

    from youpii.provision import OnlineSite
    from youpii.web import app as webapp

    monkeypatch.setattr(webapp, "PURGE_DELAY", 0.05)
    parcours.store("studio").save(plan)
    OnlineSite(url="https://studio.ktekhosting.com", domain="studio.ktekhosting.com",
               purge_secret="cle").save(parcours.store("studio").dir / "en_ligne.json")
    ts = str(int(_time.time()))
    sig = hmac.new(b"cle", ts.encode(), hashlib.sha256).hexdigest()
    # Youpi local (réglage par défaut) : refus de toute demande venue d'ailleurs ou par le proxy.
    assert web.post("/api/purge/studio", json={"ts": ts, "sig": sig}).status_code == 404
    web = TestClient(web.app, client=("127.0.0.1", 50000))
    assert web.post("/api/purge/studio", json={"ts": ts, "sig": sig},
                    headers={"X-Forwarded-For": "1.2.3.4"}).status_code == 404
    assert web.post("/api/purge/studio", json={"ts": ts, "sig": "faux"}).status_code == 403
    assert web.post("/api/purge/inconnu", json={"ts": ts, "sig": sig}).status_code == 403
    old = str(int(_time.time()) - 900)
    old_sig = hmac.new(b"cle", old.encode(), hashlib.sha256).hexdigest()
    assert web.post("/api/purge/studio", json={"ts": old, "sig": old_sig}).status_code == 403
    assert web.post("/api/purge/../x", json={"ts": ts, "sig": sig}).status_code == 404
    for _ in range(3):  # rafale de modifications : un seul vidage
        assert web.post("/api/purge/studio", json={"ts": ts, "sig": sig}).status_code == 204
    _time.sleep(0.3)
    assert no_cloudflare_purge == ["studio.ktekhosting.com"]


def test_conversation_survives_a_restart(tmp_path, monkeypatch, brief, plan):
    """Mise à jour du chat : la conversation reprend là où elle était (Redis)."""
    from youpii.web.etat import MemoryStore

    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    monkeypatch.delenv("YOUPII_WEB_CODE", raising=False)
    monkeypatch.setattr(parcours, "generate", lambda b, site_id, progress: (parcours.store(site_id).save(plan), plan))
    store = MemoryStore()

    def restore(state):
        interview = FakeInterview(brief)
        interview.turns = state["turns"]
        return interview

    def app():
        return TestClient(create_app(interview_factory=lambda: FakeInterview(brief), store=store,
                                     restore_interview=restore))

    first = app()
    sid = first.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    before = wait(first, sid)
    first.app.state.save_sessions()
    assert sid in store.data

    second = app()  # nouveau processus : rien en mémoire
    again = second.get(f"/api/sessions/{sid}").json()
    assert again["messages"] == before["messages"]
    second.post(f"/api/sessions/{sid}/messages", json={"texte": "Studio Lagune"})
    data = wait(second, sid)
    assert data["site"] and data["etat"] == "apercu"

    # Travail en cours pendant le redémarrage : le client est prévenu et peut relancer.
    import json

    second.app.state.save_sessions()
    state = json.loads(store.data[sid])
    state["occupe"], state["boot"] = True, "ancien"
    store.data[sid] = json.dumps(state)
    third = app()
    data = third.get(f"/api/sessions/{sid}").json()
    assert not data["occupe"] and data["messages"][-1]["role"] == "erreur"
    assert third.get("/api/sessions/inconnue-1234").status_code == 404


def test_interview_state_round_trip():
    from anthropic.types import TextBlock, ToolUseBlock

    from youpii.ai import Interview

    interview = Interview(client=None, messages=[
        {"role": "user", "content": "Bonjour"},
        {"role": "assistant", "content": [TextBlock(type="text", text="Quel nom ?"),
                                          ToolUseBlock(type="tool_use", id="t1", name="proposer_choix",
                                                       input={"question": "Q", "options": ["a", "b"]})]},
    ], pending_choice="t1")
    import json

    state = json.loads(json.dumps(interview.to_state()))
    restored = Interview.from_state(state)
    assert restored.messages[1]["content"][1] == {"type": "tool_use", "id": "t1", "name": "proposer_choix",
                                                 "input": {"question": "Q", "options": ["a", "b"]}}
    assert restored.pending_choice == "t1"


def test_pixel_config_has_prefix_and_real_pro_value_without_personal_data(web):
    from youpii import config
    cfg = web.get("/api/config").json()
    assert cfg["pixel"] == {"prefixe": "Youpi", "pro_valeur": config.PRO_PRIX_VALEUR, "devise": "XOF"}
    assert config.PRO_PRIX_VALEUR == 30000.0  # « 30 000 » par défaut : nombre lu dans le prix affiché


def test_pixel_event_names_in_chat_page():
    from pathlib import Path
    import youpii.web as w
    page = (Path(w.__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
    for name in ("StartChat", "SiteGenerated", "SitePublished", "UpgradeClick"):
        assert f"track('{name}'" in page
    assert "'Youpi" not in page.split("function track")[1].split("function upgradeParams")[0]  # pas de nom en dur
    assert "track('SitePublished', true)" in page and "st.etat === 'en_ligne'" in page
    assert "utm: UTM" in page


def test_utm_are_kept_with_the_site_and_the_account(web_comptes, mails, brief, monkeypatch):
    import json
    from youpii import comptes
    from youpii.web import app as webapp

    monkeypatch.setattr(parcours, "online_ready", lambda: True)
    monkeypatch.setattr(parcours, "go_online", lambda site_id, progress, **k: parcours.OnlineResult(
        "https://x.youpihosting.com", 1, "a", "p", parcours.store(site_id).dir))
    utm = {"utm_source": "facebook", "utm_campaign": "lancement", "email": "x@y.bj", "utm_term": "a" * 500}
    sid = web_comptes.post("/api/sessions", json={"confidentialite": True, "utm": utm}).json()["id"]
    wait(web_comptes, sid)
    say(web_comptes, sid, webapp.NON)
    data = say(web_comptes, sid, "go")
    site = data["site"]
    kept = json.loads((parcours.store(site).dir / "utm.json").read_text())
    assert kept == {"utm_source": "facebook", "utm_campaign": "lancement", "utm_term": "a" * 150}
    data = publish(web_comptes, sid)
    assert data["etat"] == "verification"
    if not mails:
        say(web_comptes, sid, "pub@exemple.bj")
    email = mails[-1][0]
    data = say(web_comptes, sid, mails[-1][1])
    assert data["etat"] == "en_ligne"
    assert comptes.find(email)["utm"][site] == kept
