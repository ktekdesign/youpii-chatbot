"""Tests du handoff signé WordPress -> Youpii."""

import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from youpii import config, comptes, offre, parcours
from youpii.provision import OnlineSite
from youpii.web.app import create_app


class FakeRedis:
    def __init__(self):
        self.values = {}

    def set(self, key, value, ex=None, nx=False):
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True

    def getdel(self, key):
        return self.values.pop(key, None)


class FakeStore:
    def __init__(self):
        self.redis = FakeRedis()
        self.values = {}

    def load(self, sid):
        return self.values.get(sid)

    def save(self, sid, state, ttl):
        self.values[sid] = state

    def delete(self, sid):
        self.values.pop(sid, None)


@pytest.fixture
def sso_site(tmp_path, monkeypatch, plan):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path / "versions"))
    monkeypatch.setattr(config, "CHAT_URL", "https://chat.example.test")
    monkeypatch.setenv("YOUPII_COMPTES", str(tmp_path / "comptes.json"))
    site_id = "atelier-demo"
    email = "client@example.test"
    (tmp_path / "comptes.json").write_text(
        json.dumps({email: {"sites": [site_id]}}), encoding="utf-8"
    )
    store = parcours.store(site_id)
    store.save(plan)
    site = OnlineSite(
        url="https://atelier.example.test",
        domain="atelier.example.test",
        email_compte=email,
        admin_secret="s" * 64,
        site_id=site_id,
        etapes=["wordpress"],
    )
    site.save(store.dir / "en_ligne.json")
    monkeypatch.setattr(offre, "chat_editable", lambda _site_id: True)
    monkeypatch.setattr(offre, "read", lambda _site_id: {"formule": offre.PAYANT})
    return site_id, email, site.admin_secret


def signed_headers(site_id, secret, user_id=7, consent=True, timestamp=None, nonce=None):
    timestamp = str(int(time.time()) if timestamp is None else timestamp)
    nonce = nonce or "N" * 43
    canonical = "\n".join([timestamp, nonce, site_id, str(user_id), str(int(consent))])
    signature = hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
    return {
        "X-Youpii-Site-Id": site_id,
        "X-Youpii-Timestamp": timestamp,
        "X-Youpii-Nonce": nonce,
        "X-Youpii-Signature": signature,
    }


def test_wordpress_sso_requires_redis_and_explicit_consent(tmp_path, monkeypatch, brief):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    monkeypatch.delenv("YOUPII_REDIS_URL", raising=False)
    client = TestClient(create_app(interview_factory=lambda: object()))
    assert client.post(
        "/api/wordpress/sso/issue",
        json={"wp_user_id": 7, "privacy_consent": False},
    ).status_code == 400
    assert client.post(
        "/api/wordpress/sso/issue",
        json={"wp_user_id": 7, "privacy_consent": True},
    ).status_code == 503


def test_wordpress_sso_issues_and_consumes_one_time_code(sso_site, brief):
    site_id, _email, secret = sso_site
    redis_store = FakeStore()
    client = TestClient(create_app(interview_factory=lambda: object(), store=redis_store))
    headers = signed_headers(site_id, secret)

    issued = client.post(
        "/api/wordpress/sso/issue",
        json={"wp_user_id": 7, "privacy_consent": True},
        headers=headers,
    )
    assert issued.status_code == 200
    code = issued.json()["code"]
    assert issued.json()["expires_in"] == 60

    exchanged = client.post("/api/wordpress/sso/exchange", json={"code": code})
    assert exchanged.status_code == 200
    sid = exchanged.json()["id"]
    state = client.get(f"/api/sessions/{sid}")
    assert state.status_code == 200
    assert state.json()["site"] == site_id
    assert state.json()["etat"] == "apercu"
    assert state.json()["compte"] == "client@example.test"

    replay = client.post("/api/wordpress/sso/exchange", json={"code": code})
    assert replay.status_code == 401


def test_wordpress_sso_rejects_bad_signature_and_replayed_nonce(sso_site):
    site_id, _email, secret = sso_site
    client = TestClient(create_app(interview_factory=lambda: object(), store=FakeStore()))
    headers = signed_headers(site_id, secret)
    bad = dict(headers, **{"X-Youpii-Signature": "0" * 64})
    assert client.post(
        "/api/wordpress/sso/issue",
        json={"wp_user_id": 7, "privacy_consent": True},
        headers=bad,
    ).status_code == 401

    payload = {"wp_user_id": 7, "privacy_consent": True}
    assert client.post("/api/wordpress/sso/issue", json=payload, headers=headers).status_code == 200
    assert client.post("/api/wordpress/sso/issue", json=payload, headers=headers).status_code == 409


def test_wordpress_sso_rejects_expired_signature(sso_site):
    site_id, _email, secret = sso_site
    client = TestClient(create_app(interview_factory=lambda: object(), store=FakeStore()))
    headers = signed_headers(site_id, secret, timestamp=int(time.time()) - 120)
    assert client.post(
        "/api/wordpress/sso/issue",
        json={"wp_user_id": 7, "privacy_consent": True},
        headers=headers,
    ).status_code == 401



def test_wordpress_sso_rechecks_plan_eligibility_at_exchange(sso_site, monkeypatch):
    site_id, _email, secret = sso_site
    client = TestClient(create_app(interview_factory=lambda: object(), store=FakeStore()))
    issued = client.post(
        "/api/wordpress/sso/issue",
        json={"wp_user_id": 7, "privacy_consent": True},
        headers=signed_headers(site_id, secret),
    )
    assert issued.status_code == 200

    monkeypatch.setattr(offre, "chat_editable", lambda _site_id: False)
    code = issued.json()["code"]
    assert client.post("/api/wordpress/sso/exchange", json={"code": code}).status_code == 403
    assert client.post("/api/wordpress/sso/exchange", json={"code": code}).status_code == 401
