import anthropic
import httpx

from youpii import alertes, config


def _anthropic_error(cls, status, message="erreur"):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(message, response=httpx.Response(status, request=request), body=None)


def test_alert_goes_to_email_and_telegram_once(monkeypatch):
    sent, mails = [], []

    def handler(request):
        sent.append(request)
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(config, "TELEGRAM_TOKEN", "123:secret")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(config, "ALERTE_EMAIL", "equipe@exemple.org")
    monkeypatch.setattr("youpii.comptes.mail_ready", lambda: True)
    monkeypatch.setattr("youpii.comptes.send_mail", lambda to, subject, body: mails.append((to, subject)))
    real = alertes._telegram
    monkeypatch.setattr(alertes, "_telegram",
                        lambda text: real(text, http=httpx.Client(transport=httpx.MockTransport(handler))))
    assert alertes.alert("mise en ligne en échec", "détail", key="k")
    assert not alertes.alert("mise en ligne en échec", "détail", key="k")  # pas de rafale
    assert mails == [("equipe@exemple.org", "[Youpi] mise en ligne en échec")]
    assert len(sent) == 1 and sent[0].url.path == "/bot123:secret/sendMessage"
    import json

    assert json.loads(sent[0].content)["chat_id"] == "42"


def test_describe_ai_errors():
    assert alertes.describe(_anthropic_error(anthropic.AuthenticationError, 401))[0] == "ia-cle"
    assert alertes.describe(_anthropic_error(anthropic.RateLimitError, 429))[0] == "ia-limite"
    credit = _anthropic_error(anthropic.BadRequestError, 400, "Your credit balance is too low to access the API")
    key, subject = alertes.describe(credit)
    assert key == "ia-credit" and "crédit" in subject
    assert alertes.describe(_anthropic_error(anthropic.InternalServerError, 529))[0] == "ia-panne"


def test_network_errors_never_leak_keys(monkeypatch):
    request = httpx.Request("GET", "https://pixabay.com/api/?key=CLE-SECRETE&q=ecole")
    err = httpx.HTTPStatusError("429", request=request, response=httpx.Response(429, request=request))
    got = []
    monkeypatch.setattr(alertes, "alert", lambda subject, body, key=None: got.append((key, subject, body)))
    alertes.report(err, "génération du site x")
    key, subject, body = got[0]
    assert "Pixabay" in subject and "429" in subject
    assert "CLE-SECRETE" not in subject + body + key


def test_sentry_scrubs_emails_and_headers():
    event = {"exception": {"values": [{"value": "compte client@exemple.org introuvable"}]},
             "request": {"headers": {"Cookie": "x", "CF-Connecting-IP": "1.2.3.4", "Accept": "*/*"}, "data": "{}"}}
    out = alertes._before_send(event, {})
    assert out["exception"]["values"][0]["value"] == "compte [e-mail] introuvable"
    assert out["request"]["headers"] == {"Accept": "*/*"} and "data" not in out["request"]


def test_telegram_chat_ids():
    def handler(request):
        return httpx.Response(200, json={"result": [
            {"message": {"chat": {"id": 42, "first_name": "Christian"}}},
            {"message": {"chat": {"id": 42, "first_name": "Christian"}}},
        ]})

    assert alertes.telegram_chat_ids(httpx.Client(transport=httpx.MockTransport(handler))) == [("42", "Christian")]
