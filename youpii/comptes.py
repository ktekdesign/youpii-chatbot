"""Comptes clients : une adresse e-mail et les sites créés avec elle.

Un client qui revient prouve que l'adresse est à lui avec un code à 6 chiffres envoyé
par e-mail, puis retrouve ses sites pour les modifier.
"""

from __future__ import annotations

import hashlib
import logging
import hmac
import json
import os
import re
import secrets
import smtplib
import threading
import time
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path

from . import coffre, config

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
CODE_TTL = config.CODE_MINUTES * 60  # validité d'un code (YOUPII_CODE_MINUTES)
MAX_TRIES = config.CODE_ESSAIS  # essais par code
MAX_CODES_PER_HOUR = config.CODES_PAR_HEURE  # envois par adresse

_lock = threading.Lock()
log = logging.getLogger("youpii.comptes")


def clean_email(text: str) -> str | None:
    email = text.strip().lower()
    return email if EMAIL_RE.match(email) and len(email) <= 200 else None


def disposable(email: str) -> bool:
    """Adresse jetable (domaine ou sous-domaine d'un domaine de YOUPII_DOMAINES_JETABLES) ?"""
    domain = email.rsplit("@", 1)[-1].lower()
    return any(domain == d or domain.endswith("." + d) for d in config.DOMAINES_JETABLES)


def accounts_path() -> Path:
    custom = os.environ.get("YOUPII_COMPTES")
    return Path(custom) if custom else Path(config.VERSIONS_DIR).resolve().parent / "comptes.json"


def _load() -> dict:
    path = accounts_path()
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def find(email: str) -> dict | None:
    return _load().get(email)


def add_site(email: str, site_id: str, ispc_username: str = "") -> None:
    """Crée le compte au besoin et y range le site (sans doublon).

    `ispc_username` : client ISPConfig du compte, retenu au premier site mis en ligne."""
    with _lock:
        data = _load()
        account = data.setdefault(email, {"cree": time.strftime("%Y-%m-%d"), "sites": []})
        if site_id not in account["sites"]:
            account["sites"].append(site_id)
        if ispc_username and not account.get("ispc"):
            account["ispc"] = ispc_username
        _save(data)


def remove_site(email: str, site_id: str) -> None:
    with _lock:
        data = _load()
        if email in data and site_id in data[email].get("sites", []):
            data[email]["sites"].remove(site_id)
            _save(data)


def _save(data: dict) -> None:
    path = accounts_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


# --- Codes de vérification -----------------------------------------------------------------

def _digest(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


@dataclass
class PendingCode:
    email: str
    digest: str  # vide si l'adresse n'a pas de compte : aucun code ne peut alors convenir
    expires: float
    tries: int = 0

    def check(self, text: str) -> bool | None:
        """True si bon, False si faux, None si le code n'est plus utilisable (expiré, trop d'essais)."""
        if time.time() > self.expires or self.tries >= MAX_TRIES:
            return None
        self.tries += 1
        code = re.sub(r"\D", "", text)
        return bool(self.digest) and hmac.compare_digest(_digest(code), self.digest)


@dataclass
class CodeLimiter:
    """Limite les envois par adresse (évite d'inonder une boîte mail)."""
    sent: dict[str, list[float]] = field(default_factory=dict)

    def allow(self, email: str) -> bool:
        now = time.time()
        with _lock:
            recent = [t for t in self.sent.get(email, []) if now - t < 3600]
            if len(recent) >= MAX_CODES_PER_HOUR:
                self.sent[email] = recent
                return False
            self.sent[email] = recent + [now]
            return True


def new_code(email: str, exists: bool, send) -> PendingCode:
    """Envoie un code si le compte existe. Sans compte, rien n'est envoyé mais la réponse
    au client est la même : on ne révèle pas quelles adresses sont clientes."""
    if not exists:
        # Rien n'est envoyé (le client voit la même réponse) : utile à savoir quand on teste.
        log.warning("code non envoyé : aucun compte pour %s", email)
        return PendingCode(email, "", time.time() + CODE_TTL)
    code = f"{secrets.randbelow(10**6):06d}"
    send(email, code)
    return PendingCode(email, _digest(code), time.time() + CODE_TTL)


# --- Envoi des e-mails ---------------------------------------------------------------------

def mail_ready() -> bool:
    return bool(os.environ.get("YOUPII_SMTP_HOST") and os.environ.get("YOUPII_SMTP_FROM"))


CODE_MAIL = {
    "fr": ("Votre code Youpi : {code}",
           "Bonjour,\n\nVoici votre code pour retrouver vos sites dans Youpi : {code}\n\n"
           "Il est valable {minutes} minutes. Si vous n'avez rien demandé, ignorez ce message.\n\nL'équipe Youpi\nYoupi est un produit de KTEKDESIGN (ktekdesign.com)\n"),
    "en": ("Your Youpi code: {code}",
           "Hello,\n\nHere is your code to access your websites in Youpi: {code}\n\n"
           "It is valid for {minutes} minutes. If you did not ask for it, ignore this message.\n\nThe Youpi team\nYoupi is a product of KTEKDESIGN (ktekdesign.com)\n"),
    "pt": ("O seu código Youpi: {code}",
           "Olá,\n\nEste é o seu código para aceder aos seus sites no Youpi: {code}\n\n"
           "É válido durante {minutes} minutos. Se não o pediu, ignore esta mensagem.\n\nA equipa Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)\n"),
    "pt-BR": ("Seu código Youpi: {code}",
              "Olá,\n\nAqui está seu código para acessar seus sites no Youpi: {code}\n\n"
              "Ele vale por {minutes} minutos. Se você não pediu, ignore esta mensagem.\n\nEquipe Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)\n"),
}


def send_code_email(email: str, code: str, lang: str = "fr") -> None:
    """Envoie le code par SMTP (réglages YOUPII_SMTP_*)."""
    subject, body = CODE_MAIL.get(lang, CODE_MAIL["fr"])
    send_mail(email, subject.format(code=code), body.format(code=code, minutes=CODE_TTL // 60))
    log.warning("code envoyé à %s", email)


def send_mail(email: str, subject: str, body: str) -> None:
    """E-mail texte par SMTP (réglages YOUPII_SMTP_*)."""
    host = os.environ["YOUPII_SMTP_HOST"]
    tls = os.environ.get("YOUPII_SMTP_TLS", "starttls").lower()  # starttls, ssl ou aucun
    port = int(os.environ.get("YOUPII_SMTP_PORT") or {"ssl": 465, "aucun": 25}.get(tls, 587))
    user = os.environ.get("YOUPII_SMTP_USER", "")
    password = coffre.lire("YOUPII_SMTP_PASSWORD")

    msg = EmailMessage()
    msg["From"] = os.environ["YOUPII_SMTP_FROM"]
    msg["To"] = email
    msg["Subject"] = subject
    msg.set_content(body)
    smtp_class = smtplib.SMTP_SSL if tls == "ssl" else smtplib.SMTP
    with smtp_class(host, port, timeout=20) as smtp:
        if tls == "starttls":
            smtp.starttls()
        if user:
            smtp.login(user, password)
        refused = smtp.send_message(msg)
    if refused:
        raise RuntimeError(f"adresse refusée par le serveur d'e-mail : {refused}")
    log.info("e-mail « %s » envoyé à %s via %s:%s (%s)", subject, email, host, port, tls)


def account_of(site_id: str) -> str | None:
    """E-mail du compte qui contient ce site."""
    for email, account in _load().items():
        if site_id in account.get("sites", []):
            return email
    return None


# --- Quotas par client (adresse vérifiée) -------------------------------------------------


def _month() -> str:
    return time.strftime("%Y-%m")


def modifications_this_month(email: str) -> int:
    return int(((find(email) or {}).get("modifications") or {}).get(_month(), 0))


def count_modification(email: str) -> int:
    """Une modification faite avec le chat ; renvoie le total du mois."""
    with _lock:
        data = _load()
        account = data.setdefault(email, {"cree": time.strftime("%Y-%m-%d"), "sites": []})
        months = account.setdefault("modifications", {})
        months[_month()] = int(months.get(_month(), 0)) + 1
        for old in sorted(months)[:-3]:  # trois mois gardés
            del months[old]
        _save(data)
        return months[_month()]


def record_utm(email: str, site_id: str, utm: dict) -> None:
    """Origine publicitaire (paramètres utm_*) du site créé par ce compte."""
    if not utm:
        return
    with _lock:
        data = _load()
        account = data.setdefault(email, {"cree": time.strftime("%Y-%m-%d"), "sites": []})
        account.setdefault("utm", {}).setdefault(site_id, dict(utm))
        _save(data)


def record_free_site(email: str, site_id: str) -> None:
    """Site créé gratuitement par ce compte : compté pour toujours, même s'il est supprimé ensuite."""
    with _lock:
        data = _load()
        account = data.setdefault(email, {"cree": time.strftime("%Y-%m-%d"), "sites": []})
        started = account.setdefault("sites_gratuits", [])
        if site_id not in started:
            started.append(site_id)
        if site_id not in account["sites"]:
            account["sites"].append(site_id)
        _save(data)


def free_sites_used(email: str) -> list[str]:
    """Sites gratuits du compte (en préparation, en ligne ou supprimés) ; un site passé en Pro ne compte plus."""
    from . import offre

    started = (find(email) or {}).get("sites_gratuits", [])
    used = []
    for site_id in started:
        data = offre.read(site_id)
        if offre.PAYANT not in (data.get("formule"), data.get("ancienne_formule")):
            used.append(site_id)
    return used
