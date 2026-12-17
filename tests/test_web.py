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
    assert r.status_code == 200 and "Youpii" in r.text
    assert web.get("/api/config").json() == {"code_requis": False, "mise_en_ligne_possible": False}


def test_full_conversation(web, brief):
    sid = web.post("/api/sessions", json={}).json()["id"]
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


def test_go_online(web, brief, monkeypatch):
    monkeypatch.setattr(parcours, "online_ready", lambda: True)

    def fake_online(site_id, progress):
        progress("Sous-domaine sur Cloudflare...")
        return parcours.OnlineResult("https://studio.youpii.africa", 1, "admin-x", "pw", parcours.store(site_id).dir)

    monkeypatch.setattr(parcours, "go_online", fake_online)
    sid = web.post("/api/sessions", json={}).json()["id"]
    wait(web, sid)
    web.post(f"/api/sessions/{sid}/messages", json={"texte": "go"})
    wait(web, sid)
    assert web.post(f"/api/sessions/{sid}/mettre-en-ligne").status_code == 200
    data = wait(web, sid)
    assert data["etat"] == "en_ligne"
    assert data["en_ligne"]["url"] == "https://studio.youpii.africa"
    assert web.post(f"/api/sessions/{sid}/messages", json={"texte": "encore"}).status_code == 400


def test_errors_are_shown_to_the_client(web, monkeypatch):
    def broken(*a, **k):
        raise ValueError("service indisponible")

    monkeypatch.setattr(parcours, "generate", broken)
    sid = web.post("/api/sessions", json={}).json()["id"]
    wait(web, sid)
    web.post(f"/api/sessions/{sid}/messages", json={"texte": "go"})
    data = wait(web, sid)
    assert data["messages"][-1]["role"] == "erreur" and "service indisponible" in data["messages"][-1]["texte"]


def test_access_code(tmp_path, monkeypatch, brief):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    monkeypatch.setenv("YOUPII_WEB_CODE", "lagune")
    web = TestClient(create_app(interview_factory=lambda: FakeInterview(brief)))
    assert web.get("/api/config").json()["code_requis"] is True
    assert web.post("/api/sessions", json={"code": "faux"}).status_code == 403
    assert web.post("/api/sessions", json={"code": "lagune"}).status_code == 200


def test_unknown_session_and_media_paths(web):
    assert web.get("/api/sessions/nope").status_code == 404
    sid = web.post("/api/sessions", json={}).json()["id"]
    wait(web, sid)
    assert web.get(f"/apercu/{sid}/medias/..%2Fbrief.json").status_code == 404


def test_site_ids_do_not_collide(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    assert parcours.reserve_site_id("Studio Lagune") == "studio-lagune"
    assert parcours.reserve_site_id("Studio Lagune") == "studio-lagune-2"


def test_choice_question_is_sent_to_the_page(web):
    sid = web.post("/api/sessions", json={}).json()["id"]
    wait(web, sid)
    web.post(f"/api/sessions/{sid}/messages", json={"texte": "choix"})
    msg = wait(web, sid)["messages"][-1]
    assert msg["choix"] == {"options": ["Accueil", "Contact"], "multiple": True, "autre": True}
