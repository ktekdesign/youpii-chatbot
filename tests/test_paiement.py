"""Paiement de l'offre Pro par FedaPay : signature, relecture, montant, rejeu, parcours web."""

import hashlib
import hmac
import json
import os
import stat
import time

import httpx
import pytest

from youpii import comptes, config, domaines, langues, offre, paiement, parcours

import test_web
from test_web import publish, say, wait

web, web_comptes, mails = test_web.web, test_web.web_comptes, test_web.mails

WEBHOOK_SECRET = "whsec_test"
_REAL = paiement.FedaPay


class FakeFedaPay:
    """API FedaPay simulée : transactions créées, statut modifiable par le test."""

    def __init__(self):
        self.tx = {}
        self.next_id = 1001

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer sk_test"
        path = request.url.path
        if request.method == "POST" and path.endswith("/transactions"):
            body = json.loads(request.content)
            tx = {"id": self.next_id, "status": "pending", "amount": body["amount"],
                  "custom_metadata": body["custom_metadata"], "customer": body.get("customer")}
            self.tx[self.next_id] = tx
            self.next_id += 1
            return httpx.Response(201, json={"v1/transaction": tx})
        if request.method == "POST" and path.endswith("/token"):
            tx_id = int(path.split("/")[-2])
            return httpx.Response(200, json={"token": "tok", "url": f"https://process.fedapay.com/tok{tx_id}"})
        if request.method == "GET":
            tx_id = int(path.split("/")[-1])
            return httpx.Response(200, json={"v1/transaction": self.tx[tx_id]})
        return httpx.Response(404)

    def client(self):
        return _REAL(secret="sk_test", base="https://fake.test/v1",
                                client=httpx.Client(transport=httpx.MockTransport(self.handler)))


@pytest.fixture
def fedapay(monkeypatch, tmp_path):
    fake = FakeFedaPay()
    monkeypatch.setattr(paiement, "FedaPay", lambda *a, **k: fake.client())
    monkeypatch.setenv("YOUPII_PAIEMENTS_FICHIER", str(tmp_path / "paiements.json"))
    monkeypatch.setenv("YOUPII_FEDAPAY_SECRET_KEY", "sk_test")
    monkeypatch.setenv("YOUPII_FEDAPAY_WEBHOOK_SECRET", WEBHOOK_SECRET)
    return fake


def signed(body: bytes, secret: str = WEBHOOK_SECRET, stamp: int | None = None) -> str:
    stamp = stamp or int(time.time())
    sig = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={stamp},s={sig}"


def test_signature_is_checked_like_the_official_library():
    body = b'{"name":"transaction.approved"}'
    assert paiement.signature_valide(body, signed(body), WEBHOOK_SECRET)
    assert not paiement.signature_valide(body + b" ", signed(body), WEBHOOK_SECRET)
    assert not paiement.signature_valide(body, signed(body, "autre"), WEBHOOK_SECRET)
    assert not paiement.signature_valide(body, signed(body, stamp=int(time.time()) - 3600), WEBHOOK_SECRET)
    assert not paiement.signature_valide(body, "", WEBHOOK_SECRET)
    assert not paiement.signature_valide(body, signed(body), "")


def test_payment_applies_once_after_rereading_the_transaction(fedapay):
    created = paiement.creer("atelier", "ama@exemple.bj", "https://chat.test/paiement/retour")
    assert created["url"].startswith("https://process.fedapay.com/")
    assert stat.S_IMODE(os.stat(os.environ["YOUPII_PAIEMENTS_FICHIER"]).st_mode) == 0o600
    tx = fedapay.tx[created["id"]]
    assert tx["amount"] == int(config.PRO_PRIX_VALEUR) and tx["customer"] == {"email": "ama@exemple.bj"}
    applied = []
    apply = lambda site, email, tx_id: applied.append((site, email, tx_id))  # noqa: E731
    assert paiement.verifier(created["id"], apply) == "en_attente" and not applied
    tx["status"] = "approved"
    assert paiement.verifier(created["id"], apply) == "paye"
    assert paiement.verifier(created["id"], apply) == "deja"  # rejeu du webhook
    assert applied == [("atelier", "ama@exemple.bj", created["id"])]


def test_wrong_amount_or_site_or_unknown_transaction_is_refused(fedapay):
    created = paiement.creer("atelier", "ama@exemple.bj", "https://chat.test/r")
    fedapay.tx[created["id"]].update(status="approved", amount=100)
    applied = []
    with pytest.raises(paiement.PaiementErreur):
        paiement.verifier(created["id"], lambda *a: applied.append(a))
    other = paiement.creer("atelier", "ama@exemple.bj", "https://chat.test/r")
    fedapay.tx[other["id"]].update(status="approved", custom_metadata={"site": "autre-site"})
    with pytest.raises(paiement.PaiementErreur):
        paiement.verifier(other["id"], lambda *a: applied.append(a))
    assert paiement.verifier(999999, lambda *a: applied.append(a)) == "inconnu"
    assert applied == []


def test_webhook_event_gives_only_the_transaction_id():
    body = json.dumps({"name": "transaction.approved", "entity": {"id": 1001, "status": "approved"}}).encode()
    assert paiement.transaction_du_webhook(body) == 1001
    assert paiement.transaction_du_webhook(b'{"name":"customer.created","entity":{"id":3}}') is None
    assert paiement.transaction_du_webhook(b"pas du json") is None


def published_site(client, mails, monkeypatch):
    """Conversation dont le site est publié et rangé dans un compte vérifié."""
    from youpii.web import app as webapp

    monkeypatch.setattr(parcours, "online_ready", lambda: True)
    monkeypatch.setattr(parcours, "go_online", lambda site_id, progress, **k: parcours.OnlineResult(
        "https://x.youpihosting.com", 1, "a", "p", parcours.store(site_id).dir))
    sid = client.post("/api/sessions", json={"confidentialite": True}).json()["id"]
    wait(client, sid)
    say(client, sid, webapp.NON)
    site = say(client, sid, "go")["site"]
    publish(client, sid)
    if not mails:
        say(client, sid, "pay@exemple.bj")
    data = say(client, sid, mails[-1][1])
    assert data["etat"] == "en_ligne"
    return sid, site, data["compte"]


def choose_domain(client, sid, site, monkeypatch, domain, status=domaines.LIBRE, existing=False):
    monkeypatch.setattr(domaines, "disponible", lambda d, client=None: status)
    assert client.post(f"/api/sessions/{sid}/pro", json={"site": site}).status_code == 200
    data = wait(client, sid)
    assert data["etat"] == "domaine" and data["messages"][-1]["texte"] == langues.CHAT["fr"]["domaine_question"]
    say(client, sid, langues.CHAT["fr"]["btn_domaine_existant" if existing else "btn_domaine_nouveau"])
    return say(client, sid, domain)


def test_taken_domain_gets_free_suggestions_and_no_pay_button(web_comptes, mails, brief, fedapay, monkeypatch):
    sid, site, _ = published_site(web_comptes, mails, monkeypatch)
    monkeypatch.setattr(domaines, "suggestions", lambda d, allowed, client=None, limit=3: ["monatelier.bj"])
    data = choose_domain(web_comptes, sid, site, monkeypatch, "monatelier.com", status=domaines.PRIS)
    last = data["messages"][-1]
    assert "déjà pris" in last["texte"] and last["choix"]["options"] == ["monatelier.bj"] and "payer" not in last
    assert web_comptes.post(f"/api/sessions/{sid}/payer", json={"site": site}).status_code == 409
    monkeypatch.setattr(domaines, "disponible", lambda d, client=None: domaines.LIBRE)
    data = say(web_comptes, sid, "monatelier.bj")
    assert data["messages"][-1]["payer"]["etape"] == "payer"
    assert web_comptes.post(f"/api/sessions/{sid}/payer", json={"site": site}).status_code == 200
    assert paiement.lire(max(fedapay.tx))["domaine"] == "monatelier.bj"


def test_existing_domain_can_pay_then_whatsapp_for_setup(web_comptes, mails, brief, fedapay, monkeypatch):
    sid, site, _ = published_site(web_comptes, mails, monkeypatch)
    data = choose_domain(web_comptes, sid, site, monkeypatch, "https://www.MonSite.bj/", status=domaines.PRIS, existing=True)
    assert "monsite.bj" in data["messages"][-1]["texte"] and data["messages"][-1]["payer"]["etape"] == "payer"
    assert web_comptes.post(f"/api/sessions/{sid}/payer", json={"site": site}).status_code == 200
    order = paiement.lire(max(fedapay.tx))
    assert order["domaine"] == "monsite.bj" and order["domaine_type"] == "existant"


def test_domain_names_are_cleaned():
    assert domaines.clean("https://www.MonSite.com/contact") == "monsite.com"
    assert domaines.clean("mon site.com") is None and domaines.clean("monsite") is None
    assert domaines.clean("café.com") is None and domaines.clean("-x.com") is None


def test_pay_in_chat_then_webhook_activates_pro(web_comptes, mails, brief, fedapay, monkeypatch):
    sid, site, email = published_site(web_comptes, mails, monkeypatch)
    sent = []
    monkeypatch.setattr(comptes, "mail_ready", lambda: True)
    monkeypatch.setattr(comptes, "send_mail", lambda to, subject, body: sent.append((to, subject, body)))
    assert web_comptes.get("/api/config").json()["paiement_en_ligne"] is True
    # Pas de paiement avant le choix du domaine.
    assert web_comptes.post(f"/api/sessions/{sid}/payer", json={"site": site}).status_code == 409
    choose_domain(web_comptes, sid, site, monkeypatch, "monatelier.com")
    r = web_comptes.post(f"/api/sessions/{sid}/payer", json={"site": site})
    assert r.status_code == 200 and r.json()["url"].startswith("https://process.fedapay.com/")
    # Un autre site que ceux du compte : refusé.
    assert web_comptes.post(f"/api/sessions/{sid}/payer", json={"site": "pas-a-moi"}).status_code == 403
    tx_id = max(fedapay.tx)
    body = json.dumps({"name": "transaction.approved", "entity": {"id": tx_id}}).encode()
    # Signature fausse : refusé, rien d'activé (même si la transaction est payée).
    fedapay.tx[tx_id]["status"] = "approved"
    bad = web_comptes.post("/api/paiement/fedapay", content=body, headers={"X-FEDAPAY-SIGNATURE": signed(body, "x")})
    assert bad.status_code == 400 and offre.read(site).get("formule") != offre.PAYANT
    ok = web_comptes.post("/api/paiement/fedapay", content=body, headers={"X-FEDAPAY-SIGNATURE": signed(body)})
    assert ok.status_code == 200 and ok.json()["resultat"] == "paye"
    data = offre.read(site)
    assert data["formule"] == offre.PAYANT and data["fin"]
    assert data["domaine_demande"] == "monatelier.com" and data["domaine_type"] == "nouveau"
    assert len(sent) == 1 and sent[0][0] == email and "Paiement reçu" in sent[0][1]
    again = web_comptes.post("/api/paiement/fedapay", content=body, headers={"X-FEDAPAY-SIGNATURE": signed(body)})
    assert again.json()["resultat"] == "deja" and offre.read(site)["fin"] == data["fin"]
    # Retour du client et statut pour l'événement Purchase : montant et devise seulement.
    page = web_comptes.get(f"/paiement/retour?id={tx_id}&langue=fr").text
    assert "offre Pro" in page and f"paye={tx_id}" in page
    assert web_comptes.get(f"/api/paiement/{tx_id}/statut").json() == {
        "paye": True, "valeur": int(config.PRO_PRIX_VALEUR), "devise": "XOF"}


def test_payments_per_conversation_are_limited(web_comptes, mails, brief, fedapay, monkeypatch):
    monkeypatch.setattr(config, "PAIEMENTS_PAR_CONVERSATION", 1)
    sid, site, _ = published_site(web_comptes, mails, monkeypatch)
    choose_domain(web_comptes, sid, site, monkeypatch, "monatelier.com")
    assert web_comptes.post(f"/api/sessions/{sid}/payer", json={"site": site}).status_code == 200
    assert web_comptes.post(f"/api/sessions/{sid}/payer", json={"site": site}).status_code == 429


def test_availability_uses_rdap_then_dns(monkeypatch):
    monkeypatch.setattr(domaines, "_bootstrap", {"t": 0.0, "services": {}})

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "dns.json" in url:
            return httpx.Response(200, json={"services": [[["com"], ["https://rdap.example/"]]]})
        if url.endswith("/domain/libre.com"):
            return httpx.Response(404)
        if url.endswith("/domain/pris.com"):
            return httpx.Response(200, json={})
        if "dns-query" in url:  # pas de RDAP pour .bj : DNS sur HTTPS
            return httpx.Response(200, json={"Status": 3 if "libre.bj" in url else 0,
                                             "Answer": [] if "libre.bj" in url else [{"data": "ns1."}]})
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert domaines.disponible("libre.com", client) == domaines.LIBRE
    assert domaines.disponible("pris.com", client) == domaines.PRIS
    assert domaines.disponible("libre.bj", client) == domaines.PROBABLE  # sans RDAP : à confirmer
    assert domaines.disponible("pris.bj", client) == domaines.PRIS
