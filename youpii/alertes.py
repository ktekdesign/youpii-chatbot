"""Alertes pour l'équipe : e-mail (YOUPII_ALERTE_EMAIL), Telegram (YOUPII_TELEGRAM_*) et Sentry.

Une alerte ne bloque jamais le client et n'est jamais répétée en rafale : la même alerte
(même clé) n'est renvoyée qu'après YOUPII_ALERTE_DELAI secondes. Aucun secret dans le
texte : les erreurs réseau sont résumées (hôte et code), jamais l'adresse complète, qui
peut contenir une clé (Pixabay la met dans l'adresse)."""

from __future__ import annotations

import logging
import re
import threading
import time

import httpx

from . import config

log = logging.getLogger(__name__)

_last: dict[str, float] = {}
_lock = threading.Lock()
TELEGRAM_API = "https://api.telegram.org"
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def telegram_ready() -> bool:
    return bool(config.TELEGRAM_TOKEN and config.TELEGRAM_CHAT_ID)


def _telegram(text: str, http: httpx.Client | None = None) -> None:
    http = http or httpx.Client(timeout=10)
    try:
        r = http.post(f"{TELEGRAM_API}/bot{config.TELEGRAM_TOKEN}/sendMessage",
                      json={"chat_id": config.TELEGRAM_CHAT_ID, "text": text[:4000],
                            "disable_web_page_preview": True})
        if r.status_code != 200:
            log.error("alerte Telegram refusée (%s)", r.status_code)
    except httpx.HTTPError as err:  # l'adresse contient le jeton : seulement le type d'erreur
        log.error("alerte Telegram non envoyée : %s", type(err).__name__)


def _email(subject: str, body: str) -> None:
    from . import comptes

    if not config.ALERTE_EMAIL or not comptes.mail_ready():
        return
    try:
        comptes.send_mail(config.ALERTE_EMAIL, "[Youpi] " + subject, body)
    except Exception as err:  # noqa: BLE001
        log.error("alerte e-mail non envoyée : %s", type(err).__name__)


def alert(subject: str, body: str = "", key: str | None = None) -> bool:
    """Prévient l'équipe. Renvoie False si la même alerte vient d'être envoyée."""
    log.error("ALERTE %s\n%s", subject, body)
    key = key or subject
    with _lock:
        now = time.time()
        if now - _last.get(key, 0) < config.ALERTE_DELAI:
            return False
        _last[key] = now
    _email(subject, body)
    if telegram_ready():
        _telegram(f"⚠️ Youpi : {subject}\n\n{body}".strip())
    return True


def describe(err: BaseException) -> tuple[str, str]:
    """(clé, titre) d'une erreur, en clair pour l'équipe, sans secret."""
    import anthropic

    text = str(err)
    if isinstance(err, anthropic.AuthenticationError):
        return "ia-cle", "IA : clé Anthropic refusée (ANTHROPIC_API_KEY)"
    if isinstance(err, anthropic.PermissionDeniedError):
        return "ia-acces", "IA : accès refusé par Anthropic"
    if isinstance(err, anthropic.RateLimitError):
        return "ia-limite", "IA : limite Anthropic atteinte (débit ou dépenses)"
    if isinstance(err, anthropic.BadRequestError) and "credit balance" in text.lower():
        return "ia-credit", "IA : crédit Anthropic épuisé, le chat ne peut plus répondre"
    if isinstance(err, anthropic.APIStatusError) and err.status_code >= 500:
        return "ia-panne", f"IA : service Anthropic indisponible ({err.status_code})"
    if isinstance(err, anthropic.APIConnectionError):
        return "ia-connexion", "IA : connexion à Anthropic impossible"
    if isinstance(err, httpx.HTTPStatusError):
        host = err.request.url.host
        name = "Photos (Pixabay)" if "pixabay" in host else "Photos (Pexels)" if "pexels" in host else host
        return f"http-{host}-{err.response.status_code}", f"{name} : erreur {err.response.status_code}"
    if isinstance(err, httpx.HTTPError):
        host = err.request.url.host if getattr(err, "_request", None) is not None else "?"
        return f"http-{host}", f"Connexion impossible à {host} ({type(err).__name__})"
    return f"erreur-{type(err).__name__}", f"Erreur {type(err).__name__}"


def _safe_detail(err: BaseException) -> str:
    if isinstance(err, httpx.HTTPError):
        return type(err).__name__  # str() contiendrait l'adresse complète (et sa clé)
    return str(err)[:600]


def report(err: BaseException, context: str = "") -> None:
    """Erreur inattendue : Sentry (s'il est réglé) + alerte e-mail/Telegram regroupée par type."""
    capture(err)
    key, subject = describe(err)
    body = "\n".join(x for x in (context, _safe_detail(err)) if x)
    alert(subject, body, key=key)


# --- Sentry -------------------------------------------------------------------------------

def _scrub(text):
    return EMAIL_RE.sub("[e-mail]", text) if isinstance(text, str) else text


def _before_send(event, hint):
    """Masque les adresses e-mail des clients et les en-têtes sensibles avant l'envoi."""
    for exc in (event.get("exception") or {}).get("values", []):
        exc["value"] = _scrub(exc.get("value"))
    if "logentry" in event:
        event["logentry"]["message"] = _scrub(event["logentry"].get("message"))
    request = event.get("request") or {}
    request.pop("data", None)
    request.pop("cookies", None)
    headers = request.get("headers") or {}
    for h in list(headers):
        if h.lower() in ("authorization", "cookie", "x-api-key", "cf-connecting-ip", "x-forwarded-for"):
            headers.pop(h)
    return event


def init_sentry() -> bool:
    if not config.SENTRY_DSN:
        return False
    try:
        import sentry_sdk
    except ImportError:
        log.warning("YOUPII_SENTRY_DSN réglé mais sentry-sdk n'est pas installé")
        return False
    from importlib.metadata import PackageNotFoundError, version

    try:
        release = "youpi@" + version("youpii")
    except PackageNotFoundError:
        release = None
    sentry_sdk.init(dsn=config.SENTRY_DSN, send_default_pii=False, traces_sample_rate=0.0,
                    include_local_variables=False, release=release,
                    before_send=_before_send, max_request_body_size="never")
    return True


def capture(err: BaseException) -> None:
    if not config.SENTRY_DSN:
        return
    try:
        import sentry_sdk

        sentry_sdk.capture_exception(err)
    except Exception:  # noqa: BLE001
        pass


def telegram_chat_ids(http: httpx.Client | None = None) -> list[tuple[str, str]]:
    """Discussions qui ont écrit au bot : (identifiant, nom). Pour régler YOUPII_TELEGRAM_CHAT_ID."""
    http = http or httpx.Client(timeout=10)
    r = http.get(f"{TELEGRAM_API}/bot{config.TELEGRAM_TOKEN}/getUpdates")
    r.raise_for_status()
    seen = {}
    for update in r.json().get("result", []):
        chat = (update.get("message") or update.get("channel_post") or {}).get("chat") or {}
        if "id" in chat:
            name = chat.get("title") or " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x)
            seen[str(chat["id"])] = name or chat.get("username", "")
    return list(seen.items())
