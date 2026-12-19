"""Interface web du chat Youpi.

    youpii web                      # puis ouvrir http://127.0.0.1:8000

Parcours : discussion (entretien) -> génération -> aperçu et corrections -> mise en ligne.
Les longues étapes tournent en arrière-plan ; la page interroge /api/sessions/<id> pour
afficher les nouveaux messages.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from .. import alertes, budget, coffre, comptes, config, domaines, langues, offre, paiement, parcours, pro
from ..plan import is_remote

log = logging.getLogger("youpii.web")
STATIC = Path(__file__).resolve().parent / "static"
POLICY_DIR = Path(__file__).resolve().parent / "confidentialite"
PURGE_DELAY = config.PURGE_DELAI  # secondes : regroupe les modifications faites d'affilée dans l'admin
POLICY_VERSION = "2026-12-18f"  # à changer quand le texte de la politique change

MAX_TEXT = config.MESSAGE_MAX_CARACTERES  # caractères par message
MAX_TURNS = config.MESSAGES_MAX  # messages du client par session (le coût de l'API reste borné)
SESSION_TTL = int(config.CONVERSATION_HEURES * 3600)
TURNSTILE_VERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def turnstile_check(secret: str, token: str, ip: str) -> bool:
    """Vérifie auprès de Cloudflare que le jeton vient d'un humain."""
    import httpx

    if not token:
        return False
    try:
        r = httpx.post(TURNSTILE_VERIFY, data={"secret": secret, "response": token, "remoteip": ip}, timeout=10)
        return bool(r.json().get("success"))
    except (httpx.HTTPError, ValueError) as err:
        log.warning("vérification anti-robot impossible : %s", type(err).__name__)
        from .. import alertes

        alertes.alert("Anti-robots (Turnstile) injoignable : les visiteurs ne peuvent pas démarrer le chat",
                      type(err).__name__, key="turnstile")
        return False


class IpLimiter:
    """Au plus `limit` nouvelles conversations par clé (adresse IP, e-mail) sur `window` secondes."""

    def __init__(self, limit: int, window: float = 3600):
        self.limit, self.window, self.seen = limit, window, {}
        self.lock = threading.Lock()

    def allow(self, ip: str) -> bool:
        limit = self.limit() if callable(self.limit) else self.limit
        if limit <= 0:
            return True
        now = time.time()
        with self.lock:
            if len(self.seen) > 10_000:  # ménage
                self.seen = {k: v for k, v in self.seen.items() if v and now - v[-1] < self.window}
            recent = [t for t in self.seen.get(ip, []) if now - t < self.window]
            ok = len(recent) < limit
            self.seen[ip] = recent + [now] if ok else recent
            return ok


@dataclass
class ChatSession:
    id: str
    interview: object = None
    etat: str = "entretien"  # compte, entretien, apercu, publication, verification, en_ligne
    adresse: str = ""  # début de l'adresse du site (<adresse>.<domaine>) choisie pour la publication
    publication_etape: str = ""  # recap ou adresse
    emails_etape: str = ""  # menu, nom, mdp, suppr, confirmer (gestion des e-mails Pro)
    email_cible: str = ""
    langue: str = "fr"  # fr, en ou pt : langue du navigateur ou choisie sur l'accueil
    occupe: bool = False
    messages: list[dict] = field(default_factory=list)
    site_id: str = ""
    version: int = 0
    en_ligne: dict | None = None
    tours: int = 0
    # Compte : e-mail vérifié par code, étape de la vérification, sites proposés au client.
    compte: str = ""
    emails_verifies: list = field(default_factory=list)  # e-mails vérifiés par code dans cette session
    compte_etape: str = ""  # question, email, code, site
    code: object = None
    sites_proposes: dict = field(default_factory=dict)
    consentement: dict = field(default_factory=dict)  # version et date de la politique acceptée
    depense: float = 0.0  # dollars d'IA dépensés par cette conversation
    hors_sujet: int = 0  # messages sans rapport avec le site
    utm: dict = field(default_factory=dict)  # origine publicitaire (utm_*), jamais envoyée au pixel
    paiements: int = 0  # paiements en ligne ouverts dans cette conversation
    pro: dict = field(default_factory=dict)  # commande Pro en cours : site, domaine choisi, étape
    etat_avant: str = ""  # état à retrouver si le client remet le passage en Pro à plus tard
    verifs_domaine: int = 0  # vérifications de disponibilité faites dans cette conversation
    vu: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def say(self, role: str, texte: str, **extra) -> None:
        self.messages.append({"n": len(self.messages), "role": role, "texte": texte, **extra})

    def public(self, apres: int) -> dict:
        return {
            "etat": self.etat,
            "occupe": self.occupe,
            "messages": self.messages[apres:],
            "site": self.site_id,
            "version": self.version,
            "en_ligne": self.en_ligne,
            "mise_en_ligne_possible": parcours.online_ready(),
            "compte": self.compte,
            "langue": self.langue,
        }


class Start(BaseModel):
    code: str = ""
    confidentialite: bool = False  # politique de confidentialité acceptée
    langue: str = Field(default="fr", max_length=10)
    robot: str = Field(default="", max_length=2048)  # jeton Cloudflare Turnstile
    utm: dict = Field(default_factory=dict)  # paramètres utm_* de l'adresse d'arrivée


UTM_CLES = ("utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id")


def read_utm(site_id: str) -> dict:
    try:
        return clean_utm(json.loads((parcours.store(site_id).dir / "utm.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def clean_utm(raw) -> dict:
    """Garde seulement les paramètres utm_* connus, en texte court et lisible."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key in UTM_CLES:
        value = raw.get(key)
        if isinstance(value, str):
            value = "".join(c for c in value if c.isprintable())[:150].strip()
            if value:
                out[key] = value
    return out


class Lang(BaseModel):
    langue: str = Field(max_length=10)


class Payer(BaseModel):
    site: str = Field(min_length=1, max_length=120)


class Say(BaseModel):
    texte: str = Field(min_length=1, max_length=MAX_TEXT)


class WordPressSSOIssue(BaseModel):
    wp_user_id: int = Field(gt=0)
    privacy_consent: bool = False


class WordPressSSOExchange(BaseModel):
    code: str = Field(min_length=40, max_length=128)


class _SessionSpend:
    """Compteur de dépense rattaché à la conversation (budget.Compteur)."""

    def __init__(self, s: ChatSession):
        self.s = s

    @property
    def total(self) -> float:
        return self.s.depense

    @total.setter
    def total(self, value: float) -> None:
        self.s.depense = value


def say_turn(s: ChatSession, turn) -> None:
    """Message de Youpi, avec cases à cocher ou boutons radio s'il propose des choix."""
    choix = getattr(turn, "choix", None)
    if choix:
        s.say("youpii", turn.reply, choix={"options": choix.options, "multiple": choix.multiple, "autre": choix.autre})
    else:
        s.say("youpii", turn.reply)


def brief_email(site_id: str) -> str | None:
    from ..plan import Brief

    path = parcours.store(site_id).dir / "brief.json"
    if not path.exists():
        return None
    return comptes.clean_email(Brief.model_validate_json(path.read_text(encoding="utf-8")).coordonnees.email or "")


RESERVED_ADDRESSES = {"www", "mail", "webmail", "smtp", "imap", "pop", "pop3", "ftp", "ns", "ns1", "ns2", "ns3", "mx",
                      "chat", "youpi", "youpii", "admin", "api", "app", "cpanel", "ispconfig", "panel", "support",
                      "aide", "blog", "shop", "autoconfig", "autodiscover", "cdn", "status", "dev", "test",
                      "staging", "static", "assets", "dkim", "_dmarc", "postmaster", "abuse", "localhost"}
# Noms des serveurs (srv1, srv2...) : réservés aussi.
RESERVED_PATTERN = re.compile(r"^(srv|server|serveur|vps|mx|ns|mail)[0-9]*$")


def base_domain() -> str:
    from ..provision import ProvisionError, clean_domain

    value = os.environ.get("YOUPII_DOMAINE", "").strip()
    if not value:
        return "youpihosting.com"  # développement et tests ; le serveur refuse de démarrer sans (serve)
    try:
        return clean_domain(value)
    except ProvisionError as err:
        # Jamais de repli silencieux sur un autre domaine : les sites partiraient au mauvais endroit.
        raise RuntimeError(str(err)) from err


def parcours_slug(site_id: str) -> str:
    from ..provision import slugify

    return slugify(site_id)


def clean_address(text: str, domain: str) -> str:
    """Ce que le client tape (« Mon Atelier », « mon-atelier.youpihosting.com ») -> « mon-atelier »."""
    from ..provision import slugify

    text = text.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
    text = text.removesuffix("." + domain)
    slug = slugify(text, max_len=40)
    return slug if 3 <= len(slug) <= 40 and slug != "site" else ""


def online_url(site_id: str) -> str:
    import json

    try:
        state = json.loads((parcours.store(site_id).dir / "en_ligne.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return state.get("url", "") if "wordpress" in state.get("etapes", []) else ""


def partial_address(site_id: str, domain: str) -> str:
    """Adresse d'une mise en ligne commencée mais pas finie pour ce site, sinon ""."""
    import json

    try:
        state = json.loads((parcours.store(site_id).dir / "en_ligne.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    host = state.get("domain", "")
    if not state.get("etapes") or "wordpress" in state.get("etapes", []) or not host.endswith("." + domain):
        return ""
    return host.removesuffix("." + domain)


def _resolves(host: str) -> bool:
    import socket

    try:
        socket.getaddrinfo(host, 443)
        return True
    except (OSError, UnicodeError):
        return False


def address_free(slug: str, site_id: str) -> bool:
    """Libre si non réservée, non utilisée par un autre site Youpi, et sans enregistrement DNS."""
    import json

    if slug in RESERVED_ADDRESSES or RESERVED_PATTERN.match(slug):
        return False
    domain = base_domain()
    host = f"{slug}.{domain}"
    root = Path(config.VERSIONS_DIR)
    if root.is_dir():
        for state in root.glob("*/en_ligne.json"):
            if state.parent.name == site_id:
                continue
            try:
                if json.loads(state.read_text(encoding="utf-8")).get("domain") == host:
                    return False
            except (OSError, ValueError):
                continue
    if os.environ.get("YOUPII_VERIFIER_DNS", "1") == "1" and _resolves(host):
        # Un domaine avec « joker » DNS répond pour tout nom : on ne s'y fie alors pas.
        return _resolves(f"youpii-test-{secrets.token_hex(4)}.{domain}")
    return True


def address_suggestions(slug: str, site_id: str) -> list[str]:
    import json

    city = ""
    try:
        city = json.loads((parcours.store(site_id).dir / "brief.json").read_text(encoding="utf-8")).get("ville", "")
    except (OSError, ValueError):
        pass
    from ..provision import slugify

    candidates = [f"{slug}-{slugify(city)}" if city else "", f"mon-{slug}", f"{slug}-officiel"] + [f"{slug}-{i}" for i in range(2, 6)]
    out = []
    for c in candidates:
        if c and len(c) <= 40 and c not in out and address_free(c, site_id):
            out.append(c)
        if len(out) == 3:
            break
    return out


def record_free_period(site_id: str) -> str:
    return offre.record_free(site_id)


def contact_text(lang: str) -> str:
    return (langues.chat_text(lang, "contact_wa", numero=config.WHATSAPP_SUPPORT)
            if config.WHATSAPP_SUPPORT else langues.chat_text(lang, "contact_email"))


def chat_url() -> str:
    return config.CHAT_URL or f"https://chat.{base_domain()}"


def montant_text() -> str:
    return f"{paiement.montant():,}".replace(",", " ") + f" {config.DEVISE}"


def apply_payment(site_id: str, email: str, transaction_id: int) -> None:
    """Paiement FedaPay confirmé par l'API : offre Pro, réactivation, e-mail, alerte à l'équipe."""
    from .. import expiration

    data = offre.set_formule(site_id, offre.PAYANT)
    order = paiement.lire(transaction_id) or {}
    domaine, kind = order.get("domaine", ""), order.get("domaine_type", "")
    if domaine:
        offre.update(site_id, domaine_demande=domaine, domaine_type=kind)
    notes = []
    if domaine and kind == "existant":
        notes.append(f"Domaine existant à configurer : {domaine} (le client écrit sur WhatsApp)")
    elif domaine:
        sure = order.get("dispo") == domaines.LIBRE
        notes.append(f"Domaine à enregistrer : {domaine} — disponibilité "
                     + ("confirmée par le registre (RDAP)" if sure else
                        f"NON CONFIRMÉE ({order.get('dispo', '?')}) : vérifier chez le registraire avant l'achat, "
                        "proposer un autre nom ou rembourser s'il est pris"))
    try:
        if expiration.resume_if_suspended(site_id, progress=lambda *_: None):
            notes.append("site et e-mails réactivés")
    except Exception as err:  # noqa: BLE001
        notes.append(f"RÉACTIVATION À FAIRE : {type(err).__name__}: {err}")
    if config.BANNIERE:
        try:
            from .. import banniere
            from ..provision import Cloudflare, ProvisionConfig

            cfg = ProvisionConfig.from_env()
            banniere.refresh(Cloudflare(cfg.cf_token, cfg.cf_zone_id), cfg.domaine)  # plus de bannière « gratuit »
        except Exception as err:  # noqa: BLE001
            notes.append(f"bannière non mise à jour : {type(err).__name__}")
    to = email or comptes.account_of(site_id)
    if to and comptes.mail_ready():
        lang = pro.site_lang(site_id)
        try:
            comptes.send_mail(to, langues.chat_text(lang, "pro_paye_sujet"),
                              langues.chat_text(lang, "pro_paye_corps", montant=montant_text(), site=site_label(site_id),
                                                fin=data["fin"], ref=transaction_id))
        except Exception as err:  # noqa: BLE001
            notes.append(f"e-mail de confirmation non envoyé : {type(err).__name__}")
    alert_owner(f"Paiement Pro reçu : {site_id}",
                f"Site : {site_id}\nCompte : {to or '-'}\nMontant : {montant_text()}\nTransaction FedaPay : {transaction_id}\n"
                f"Offre Pro jusqu'au {data['fin']}.\n" + "".join(f"- {n}\n" for n in notes)
                + f"\nÀ faire : youpii pro {site_id} --domaine {domaine or '<domaine>'}")


def extensions_text(lang: str) -> str:
    if not config.PRO_EXTENSIONS:
        return ""
    return langues.chat_text(lang, "extensions", liste=", ".join("." + e for e in config.PRO_EXTENSIONS))


def offer_text(lang: str) -> str:
    contact = contact_text(lang)
    return langues.chat_text(lang, "offre", mois=config.MOIS_GRATUITS, domaine=base_domain(), prix=config.PRIX_AN,
                             paiement=config.PAIEMENT_INFO or langues.chat_text(lang, "paiement_defaut"),
                             contact=contact) + ("\n- " + extensions_text(lang) if config.PRO_EXTENSIONS else "")


def client_ispc(email: str) -> str:
    """Client ISPConfig du compte : celui retenu, sinon celui de son premier site en ligne."""
    import json

    account = comptes.find(email) or {}
    if account.get("ispc"):
        return account["ispc"]
    for site_id in account.get("sites", []):
        try:
            state = json.loads((parcours.store(site_id).dir / "en_ligne.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if state.get("ispc_username") and "client" in state.get("etapes", []):
            return state["ispc_username"]
    return ""


def friendly(err: Exception, lang: str = "fr") -> str:
    """Jamais de détail technique pour le client : il est dans le journal (et l'alerte)."""
    log.exception("étape en échec", exc_info=err)
    return langues.chat_text(lang, "erreur")


def alert_owner(subject: str, body: str) -> None:
    """Prévient l'équipe (e-mail et Telegram) ; ne bloque jamais le client."""
    from .. import alertes

    alertes.alert(subject, body)


# Réponses aux questions sur le compte (boutons radio), en français ; voir langues.CHAT
_fr = langues.CHAT["fr"]
OUI, NON = _fr["oui"], _fr["non"]
RENVOYER, AUTRE_EMAIL, SANS_COMPTE = _fr["renvoyer"], _fr["autre_email"], _fr["sans_compte"]
NOUVEAU_SITE = _fr["nouveau_site"]


def t(s: "ChatSession", key: str, **values) -> str:
    """Texte fixe du chat dans la langue de la conversation."""
    return langues.chat_text(s.langue, key, **values)


def policy_html(lang: str) -> str:
    """Page de la politique de confidentialité, à partir du Markdown simple de confidentialite/."""
    from html import escape

    path = POLICY_DIR / f"{lang}.md"
    if not path.exists():
        path = POLICY_DIR / "fr.md"
    out, in_list = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.rstrip()
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{escape(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if line.startswith("## "):
            out.append(f"<h2>{escape(line[3:])}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{escape(line[2:])}</h1>")
        elif line:
            out.append(f"<p>{escape(line)}</p>")
    if in_list:
        out.append("</ul>")
    body = "\n".join(out).replace("contact@ktekdesign.com", '<a href="mailto:contact@ktekdesign.com">contact@ktekdesign.com</a>')
    return (f"<!doctype html><html lang='{lang}'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'><title>Youpi</title>"
            "<style>body{font:16px/1.6 system-ui,sans-serif;color:#1d2433;max-width:760px;margin:0 auto;padding:32px 20px}"
            "h1{font-size:28px;line-height:1.2}h2{font-size:19px;margin-top:2em}a{color:#7c3aed}</style></head>"
            f"<body>{body}</body></html>")


def site_label(site_id: str) -> str:
    """« Nom du site (adresse) » pour la liste des sites d'un compte."""
    import json

    st = parcours.store(site_id)
    name, url = site_id, ""
    try:
        name = json.loads((st.dir / "brief.json").read_text(encoding="utf-8"))["nom"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        url = json.loads((st.dir / "en_ligne.json").read_text(encoding="utf-8"))["url"]
    except (OSError, ValueError, KeyError):
        pass
    return f"{name} ({url.removeprefix('https://')})" if url else name


def create_app(interview_factory: Callable[[], object] | None = None,
               send_code: Callable[[str, str], None] | None = None,
               check_robot: Callable[[str, str, str], bool] | None = None,
               classify: Callable[[str, str], object] | None = None,
               store=None, restore_interview: Callable[[dict], object] | None = None) -> FastAPI:
    """`interview_factory`, `send_code` et `check_robot` permettent aux tests de simuler
    l'entretien, l'e-mail et la vérification anti-robot."""
    from ..ai import Interview

    make_interview = interview_factory or Interview
    mail = send_code or comptes.send_code_email
    accounts_on = send_code is not None or comptes.mail_ready()
    limiter = comptes.CodeLimiter()
    if classify is None:
        def classify(text: str, offer: str):
            from .. import ai

            return ai.classify_request(text, offer)
    support_whatsapp = config.WHATSAPP_SUPPORT
    sessions: dict[str, ChatSession] = {}
    # Conversations sauvegardées (Redis) : reprises après un redémarrage du chat.
    from . import etat

    saved = store if store is not None else etat.store_from_env()
    boot = secrets.token_hex(8)
    unrestore = restore_interview or Interview.from_state
    saved_hash: dict[str, int] = {}
    access_code = coffre.lire("YOUPII_WEB_CODE")
    robot_site_key = os.environ.get("YOUPII_TURNSTILE_SITE", "")
    robot_secret = coffre.lire("YOUPII_TURNSTILE_SECRET")
    is_human = check_robot or turnstile_check
    per_ip = IpLimiter(config.CONVERSATIONS_PAR_HEURE)
    per_ip_day = IpLimiter(lambda: config.CONVERSATIONS_PAR_JOUR_IP, 86400)
    per_email_day = IpLimiter(lambda: config.CONVERSATIONS_PAR_JOUR_EMAIL, 86400)
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_app):
        yield
        if saved is not None:  # arrêt du chat (mise à jour) : dernière sauvegarde
            save_sessions()

    app = FastAPI(title="Youpi", docs_url=None, redoc_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        if request.url.path.startswith("/apercu/"):
            # L'aperçu vient de l'IA : aucun script, aucun formulaire envoyé ailleurs.
            response.headers["Content-Security-Policy"] = (
                "script-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
        else:
            response.headers.setdefault("Content-Security-Policy", "object-src 'none'; base-uri 'none'; frame-ancestors 'self'")
        return response

    def purge() -> None:
        """Efface les conversations inactives depuis plus de 24 h (promis dans la politique)."""
        now = time.time()
        for sid in [k for k, v in list(sessions.items()) if now - v.vu > SESSION_TTL and not v.occupe]:
            sessions.pop(sid, None)

    def save_sessions() -> None:
        """Enregistre les conversations qui ont changé depuis la dernière fois."""
        import json

        for sid, s in list(sessions.items()):
            try:
                state = etat.dump(s, boot)
                h = hash(json.dumps(state, sort_keys=True, ensure_ascii=False, default=str))
                if saved_hash.get(sid) != h:
                    saved.save(sid, state, SESSION_TTL)
                    saved_hash[sid] = h
            except Exception as err:  # noqa: BLE001 - une conversation en cours d'écriture : au prochain tour
                log.warning("conversation non sauvegardée : %s", type(err).__name__)
                if "redis" in type(err).__module__:
                    alertes.alert("Redis injoignable : les conversations ne sont plus sauvegardées",
                                  type(err).__name__, key="redis")
        for sid in [k for k in saved_hash if k not in sessions]:
            saved_hash.pop(sid, None)

    def save_loop() -> None:
        while True:
            time.sleep(2)
            save_sessions()

    if saved is not None:
        threading.Thread(target=save_loop, daemon=True).start()
    app.state.save_sessions = save_sessions if saved is not None else (lambda: None)

    def purge_loop() -> None:
        while True:
            time.sleep(600)
            purge()

    threading.Thread(target=purge_loop, daemon=True).start()

    def expiration_loop() -> None:
        """Rappels et suppression des sites gratuits expirés, une fois par jour (YOUPII_EXPIRATION_AUTO=1)."""
        from .. import expiration

        while True:
            try:
                expiration.run(apply=True, progress=log.warning)
            except Exception as err:  # noqa: BLE001
                log.exception("tâche d'expiration en échec")
                alertes.report(err, "Tâche quotidienne des rappels et suppressions en échec.")
            time.sleep(24 * 3600)

    if config.EXPIRATION_AUTO:
        threading.Thread(target=expiration_loop, daemon=True).start()

    def get(sid: str) -> ChatSession:
        s = sessions.get(sid)
        if not s and saved is not None and re.fullmatch(r"[A-Za-z0-9_-]{10,64}", sid):
            state = saved.load(sid)
            if state:
                s, interrupted = etat.restore(sid, state, boot, make_interview, unrestore, ChatSession, comptes.PendingCode)
                s = sessions.setdefault(sid, s)
                if interrupted:  # le chat a redémarré pendant un travail : le client relance
                    s.say("erreur", t(s, "erreur"))
        if not s:
            raise HTTPException(404, "Conversation introuvable. Recommencez.")
        s.vu = time.time()
        return s

    def background(s: ChatSession, job: Callable[[], None]) -> None:
        """Lance une étape longue ; un seul travail à la fois par conversation."""
        with s.lock:
            if s.occupe:
                raise HTTPException(409, t(s, "occupe"))
            s.occupe = True

        def run():
            try:
                with budget.portee(_SessionSpend(s), s.site_id):
                    job()
            except budget.BudgetDepasse as err:
                s.say("youpii", t(s, f"budget_{err.kind}"), aide=bool(support_whatsapp))
                if err.kind == "conversation":
                    s.tours = MAX_TURNS  # plus de message dans cette conversation
            except Exception as err:  # noqa: BLE001 - on prévient le client au lieu de planter
                s.say("erreur", friendly(err, s.langue))
                alertes.report(err, f"Conversation : étape « {s.etat} », site {s.site_id or '-'}.")
            finally:
                s.occupe = False

        threading.Thread(target=run, daemon=True).start()

    def step(s: ChatSession) -> Callable[[str], None]:
        return lambda texte: s.say("etape", langues.translate_step(s.langue, texte))

    def build(s: ChatSession, brief) -> None:
        s.langue = langues.langue(brief.langue)  # la langue choisie pendant l'entretien
        s.site_id = parcours.reserve_site_id(brief.nom)
        budget.set_site(s.site_id)
        if s.compte:
            # Le site appartient au compte vérifié dès sa création (quota de sites gratuits).
            comptes.record_free_site(s.compte, s.site_id)
        import json

        consent_file = parcours.store(s.site_id).dir / "consentement.json"
        consent_file.write_text(json.dumps(s.consentement), encoding="utf-8")
        if s.utm:  # origine publicitaire de la conversation, gardée avec le site
            (parcours.store(s.site_id).dir / "utm.json").write_text(json.dumps(s.utm), encoding="utf-8")
            if s.compte:
                comptes.record_utm(s.compte, s.site_id, s.utm)
        # Décision de Christian : la création compte dans le budget du site et du jour, pas
        # dans celui de la conversation (sauf YOUPII_BUDGET_CONVERSATION_CREATION=1).
        conversation = _SessionSpend(s) if config.BUDGET_CONVERSATION_CREATION else None
        with budget.portee(conversation, s.site_id):
            s.version, plan = parcours.generate(brief, s.site_id, progress=step(s))
        s.etat = "apercu"
        message = t(s, "site_pret")
        if plan.a_completer:
            message += f"\n\n{t(s, 'a_completer')}\n" + "\n".join(f"- {x}" for x in plan.a_completer)
        s.say("youpii", message, apercu=True)

    def radio(s: ChatSession, *keys: str) -> dict:
        return {"options": [t(s, k) for k in keys], "multiple": False, "autre": False}

    def payable_site(s: ChatSession, site_id: str) -> bool:
        """Paiement en ligne possible pour ce site : compte vérifié propriétaire, site publié."""
        return bool(site_id and s.compte and paiement.actif() and comptes.account_of(site_id) == s.compte
                    and offre.read(site_id).get("formule") in (offre.GRATUIT, offre.PAYANT))

    def start_domain_choice(s: ChatSession, site_id: str) -> None:
        """Avant de payer l'offre Pro : nouveau domaine (libre) ou domaine que le client a déjà."""
        if s.etat != "domaine":
            s.etat_avant = s.etat
        s.etat, s.pro = "domaine", {"site": site_id, "etape": "choix"}
        s.say("youpii", t(s, "domaine_question"),
              choix=radio(s, "btn_domaine_nouveau", "btn_domaine_existant", "btn_plus_tard"))

    def pay_button(s: ChatSession) -> dict:
        return {"site": s.pro["site"], "texte": t(s, "btn_payer", prix=config.PRIX_AN), "etape": "payer"}

    def domain_step(s: ChatSession, texte: str) -> None:
        order = s.pro
        if langues.answer_key(texte, "btn_plus_tard"):
            s.etat, s.pro = s.etat_avant or "apercu", {}
            s.say("youpii", t(s, "domaine_plus_tard"))
            return
        if langues.answer_key(texte, "btn_domaine_nouveau", "btn_domaine_existant"):
            kind = "nouveau" if langues.answer_key(texte, "btn_domaine_nouveau") else "existant"
            order.update(etape=kind, type=kind, domaine="")
            s.say("youpii", t(s, "domaine_quel_" + kind))
            return
        kind = order.get("type")
        if order.get("etape") not in ("nouveau", "existant", "paiement") or not kind:
            start_domain_choice(s, order.get("site", s.site_id))
            return
        domain = domaines.clean(texte)
        if not domain:
            s.say("youpii", t(s, "domaine_invalide"))
            return
        if not pro.extension_allowed(domain):
            s.say("youpii", t(s, "domaine_extension", liste=", ".join("." + e for e in config.PRO_EXTENSIONS)))
            return
        s.verifs_domaine += 1
        if s.verifs_domaine > max(1, config.DOMAINES_VERIFS_PAR_CONVERSATION):
            s.say("youpii", t(s, "domaine_trop", contact=contact_text(s.langue)), aide=bool(support_whatsapp))
            return
        status = domaines.disponible(domain)
        if kind == "existant":
            if status in (domaines.LIBRE, domaines.PROBABLE):
                order.update(etape="existant", domaine="")
                s.say("youpii", t(s, "domaine_existant_libre", domaine=domain),
                      choix=radio(s, "btn_domaine_nouveau", "btn_plus_tard"))
                return
            order.update(etape="paiement", domaine=domain, dispo=status)
            s.say("youpii", t(s, "domaine_existant_ok", domaine=domain), payer=pay_button(s))
            return
        if status == domaines.PRIS:
            order.update(etape="nouveau", domaine="")
            others = domaines.suggestions(domain, pro.extension_allowed)
            if others:
                s.say("youpii", t(s, "domaine_pris", domaine=domain) + t(s, "domaine_suggestions"),
                      choix={"options": others, "multiple": False, "autre": False})
            else:
                s.say("youpii", t(s, "domaine_pris", domaine=domain) + t(s, "domaine_autre"))
            return
        order.update(etape="paiement", domaine=domain, dispo=status)
        key = "domaine_libre" if status == domaines.LIBRE else "domaine_inconnu"
        s.say("youpii", t(s, key, domaine=domain), payer=pay_button(s))

    def say_pro_offer(s: ChatSession, site_id: str = "", **extra) -> None:
        """Offre Pro : seule façon de modifier avec le chat un site déjà en ligne."""
        site_id = site_id or s.site_id or ""
        if not site_id and len(getattr(s, "sites_proposes", {}) or {}) == 1:
            site_id = next(iter(s.sites_proposes.values()))
        online_pay = payable_site(s, site_id)
        if online_pay:
            extra["payer"] = {"site": site_id, "texte": t(s, "btn_payer", prix=config.PRIX_AN), "etape": "domaine"}
        text = t(s, "offre_pro", prix=config.PRIX_AN, contact=contact_text(s.langue),
                 paiement=t(s, "paiement_en_ligne") if online_pay else (config.PAIEMENT_INFO or t(s, "paiement_defaut")))
        if config.PRO_EXTENSIONS:
            text += "\n\n" + extensions_text(s.langue)
        s.say("youpii", text,
              aide=bool(support_whatsapp), **extra)

    def emails_menu(s: ChatSession) -> None:
        """Boîtes e-mail du domaine propre (offre Pro) : liste et actions possibles."""
        domain = pro.mail_domain(s.site_id)
        if not domain:
            s.etat, s.emails_etape = "apercu", ""
            if offre.read(s.site_id).get("formule") == offre.PAYANT:
                s.say("youpii", t(s, "email_pas_encore"))
            else:
                say_pro_offer(s)
            return
        s.etat, s.emails_etape = "emails", "menu"
        boxes = pro.mailboxes(s.site_id)
        keys = ["btn_email_creer"] if len(boxes) < config.PRO_EMAILS else []
        keys += ["btn_email_mdp", "btn_email_suppr"] if boxes else []
        s.say("youpii", t(s, "emails_menu", domaine=domain, n=len(boxes), max=config.PRO_EMAILS,
                          go=f"{config.PRO_EMAIL_GO:g}",
                          liste="\n".join(f"- {b}" for b in boxes) or t(s, "emails_aucune")),
              choix=radio(s, *keys, "btn_retour_site"))

    def mail_access(s: ChatSession) -> str:
        lines = []
        if config.WEBMAIL_URL:
            lines.append(t(s, "email_acces_webmail", url=config.WEBMAIL_URL))
        if config.MAIL_HOTE:
            lines.append(t(s, "email_acces_hote", hote=config.MAIL_HOTE))
        return "\n".join(lines)

    def emails_step(s: ChatSession, texte: str) -> None:
        from ..provision import ProvisionError

        choice = langues.answer_key(texte, "btn_email_creer", "btn_email_mdp", "btn_email_suppr",
                                    "btn_retour_site", "oui", "non")
        boxes = pro.mailboxes(s.site_id)
        if choice == "btn_retour_site":
            s.etat, s.emails_etape = "apercu", ""
            s.say("youpii", t(s, "voici_site", site=site_label(s.site_id)), apercu=True)
            return
        if choice == "btn_email_creer":
            s.emails_etape = "nom"
            s.say("youpii", t(s, "email_quel_nom", domaine=pro.mail_domain(s.site_id)))
            return
        if choice in ("btn_email_mdp", "btn_email_suppr"):
            s.emails_etape = "mdp" if choice == "btn_email_mdp" else "suppr"
            s.say("youpii", t(s, "email_choisir"), choix={"options": boxes, "multiple": False, "autre": False})
            return
        try:
            if s.emails_etape == "nom":
                email, pwd = pro.create_mailbox(s.site_id, texte)
                s.say("youpii", t(s, "email_cree", email=email, mdp=pwd, acces=mail_access(s)))
            elif s.emails_etape == "mdp" and texte in boxes:
                s.say("youpii", t(s, "email_mdp_ok", email=texte, mdp=pro.reset_mailbox_password(s.site_id, texte)))
            elif s.emails_etape == "suppr" and texte in boxes:
                s.email_cible, s.emails_etape = texte, "confirmer"
                s.say("youpii", t(s, "email_suppr_confirmer", email=texte), choix=radio(s, "oui", "non"))
                return
            elif s.emails_etape == "confirmer" and choice == "oui":
                pro.delete_mailbox(s.site_id, s.email_cible)
                s.say("youpii", t(s, "email_supprimee", email=s.email_cible))
        except pro.MailboxError as err:
            s.say("youpii", t(s, f"email_err_{err}", max=config.PRO_EMAILS))
            if str(err) in ("invalide", "existe"):
                return  # le client propose un autre nom
        except ProvisionError as err:
            # Détail technique pour l'équipe seulement, jamais montré au client.
            log.error("messagerie %s : %s", s.site_id, err)
            alertes.alert("Messagerie : action impossible", f"Site : {s.site_id}\nErreur : {err}",
                          key=f"emails-{s.site_id}")
            s.say("youpii", t(s, "email_err_serveur"))
        emails_menu(s)

    def free_quota_reached(s: ChatSession) -> bool:
        """Un client (adresse vérifiée) n'a droit qu'à YOUPII_SITES_GRATUITS_MAX sites gratuits."""
        if not s.compte or config.SITES_GRATUITS_MAX <= 0:
            return False
        used = comptes.free_sites_used(s.compte)
        if len(used) < config.SITES_GRATUITS_MAX:
            return False
        editable = [x for x in used if parcours.store(x).latest() and offre.read(x).get("formule") != offre.SUPPRIME]
        s.sites_proposes = {t(s, "modifier", site=site_label(x)): x for x in editable}
        s.etat, s.compte_etape = "compte", "site"
        s.say("youpii", t(s, "gratuit_epuise"),
              choix={"options": [*s.sites_proposes, t(s, "btn_offre_pro")], "multiple": False, "autre": False})
        return True

    def begin_interview(s: ChatSession) -> None:
        if free_quota_reached(s):
            return
        budget.verifier()
        if budget.reserve_atteinte() and not (s.compte and (comptes.find(s.compte) or {}).get("sites")):
            # La fin du budget du jour est gardée pour les clients qui ont déjà un site.
            raise budget.BudgetDepasse("jour")
        s.etat, s.compte_etape = "entretien", ""
        hello = t(s, "hello_interview")
        if s.compte:
            hello += t(s, "email_hint", email=s.compte)
        say_turn(s, s.interview.send(hello))

    def verification_first() -> bool:
        return accounts_on and config.VERIFICATION_AVANT_CHAT

    def code_choices(s: ChatSession, *keys: str) -> dict:
        # Vérification obligatoire avant le chat : pas de bouton « Continuer sans compte ».
        return radio(s, *[k for k in keys if not (k == "sans_compte" and verification_first())])

    def ask_code(s: ChatSession, email: str) -> None:
        if comptes.disposable(email):
            s.say("youpii", t(s, "email_jetable"))
            return
        if not limiter.allow(email):
            s.say("youpii", t(s, "trop_codes"), choix=code_choices(s, "autre_email", "sans_compte"))
            return
        send = mail if send_code else (lambda e, c: comptes.send_code_email(e, c, s.langue))
        # Vérification avant le chat : le code part aussi vers une nouvelle adresse (le compte
        # sera créé). Sinon, seulement vers un compte existant, sans dire lequel existe.
        exists = comptes.find(email) is not None or verification_first()
        s.code = comptes.new_code(email, exists, send)
        s.compte_etape = "code"
        s.say("youpii", t(s, "code_envoye", email=email, minutes=comptes.CODE_TTL // 60),
              choix=code_choices(s, "renvoyer", "autre_email", "sans_compte"))

    def open_site(s: ChatSession, site_id: str) -> None:
        import json

        latest = parcours.store(site_id).latest()
        if not latest:
            raise ValueError("ce site n'a pas encore de version")
        s.site_id, s.version, s.etat, s.compte_etape = site_id, latest[0], "apercu", ""
        message = t(s, "voici_site", site=site_label(site_id))
        state = parcours.store(site_id).dir / "en_ligne.json"
        if state.exists():
            message += t(s, "site_en_ligne_maj", url=json.loads(state.read_text(encoding="utf-8")).get("url", ""))
        if offre.read(site_id).get("formule") == offre.PAYANT:
            s.say("youpii", message, apercu=True, choix=radio(s, "btn_emails"))
        else:
            s.say("youpii", message, apercu=True)

    # --- Handoff SSO WordPress -> Youpii ----------------------------------------------------
    # Les codes sont stockés exclusivement dans Redis (SET NX + GETDEL). Aucun repli mémoire :
    # plusieurs workers ou redémarrages ne doivent pas permettre de rejouer un code.
    @app.post("/api/wordpress/sso/issue")
    async def wordpress_sso_issue(body: WordPressSSOIssue, request: Request):
        import hashlib
        import hmac
        from ..provision import OnlineSite

        if not body.privacy_consent:
            raise HTTPException(400, "Consentement requis.")
        if saved is None or not hasattr(saved, "redis"):
            raise HTTPException(503, "SSO indisponible : stockage Redis requis.")
        site_id = request.headers.get("x-youpii-site-id", "")
        timestamp = request.headers.get("x-youpii-timestamp", "")
        nonce = request.headers.get("x-youpii-nonce", "")
        signature = request.headers.get("x-youpii-signature", "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", site_id):
            raise HTTPException(400, "Installation invalide.")
        if not re.fullmatch(r"[0-9]{10}", timestamp) or abs(time.time() - int(timestamp)) > 60:
            raise HTTPException(401, "Demande expirée.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,96}", nonce):
            raise HTTPException(400, "Nonce invalide.")

        state_path = parcours.store(site_id).dir / "en_ligne.json"
        try:
            site = OnlineSite.load(state_path)
        except (OSError, ValueError, TypeError):
            site = None
        if not site or "wordpress" not in site.etapes or not site.admin_secret:
            raise HTTPException(403, "Installation non autorisée.")
        canonical = f"{timestamp}\n{nonce}\n{site_id}\n{body.wp_user_id}\n{int(body.privacy_consent)}"
        expected = hmac.new(site.admin_secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise HTTPException(401, "Signature invalide.")

        email = comptes.account_of(site_id)
        if not email or email != site.email_compte or site_id not in (comptes.find(email) or {}).get("sites", []):
            raise HTTPException(403, "Le site n'est pas associé à un compte vérifié.")
        if not offre.chat_editable(site_id):
            raise HTTPException(403, "L'édition assistée par chat n'est pas disponible pour cette formule.")
        if not config.CHAT_URL.startswith("https://"):
            raise HTTPException(503, "URL publique du chat non configurée.")

        redis = saved.redis
        replay_key = "youpii:sso:nonce:" + hashlib.sha256((site_id + ":" + nonce).encode()).hexdigest()
        code = secrets.token_urlsafe(36)
        code_key = "youpii:sso:code:" + hashlib.sha256(code.encode()).hexdigest()
        payload = json.dumps({"site_id": site_id, "email": email, "wp_user_id": body.wp_user_id,
                              "issued_at": int(time.time()), "consent": POLICY_VERSION})
        try:
            if not redis.set(replay_key, "1", ex=120, nx=True):
                raise HTTPException(409, "Demande déjà utilisée.")
            if not redis.set(code_key, payload, ex=60, nx=True):
                raise HTTPException(503, "Impossible de créer le code de connexion.")
        except HTTPException:
            raise
        except Exception as err:  # Redis indisponible : SSO fermé, sans repli mémoire.
            log.warning("stockage SSO indisponible : %s", type(err).__name__)
            raise HTTPException(503, "Service de connexion temporairement indisponible.") from None
        return {"code": code, "expires_in": 60}

    @app.post("/api/wordpress/sso/exchange")
    def wordpress_sso_exchange(body: WordPressSSOExchange):
        import hashlib
        from ..provision import OnlineSite

        if saved is None or not hasattr(saved, "redis"):
            raise HTTPException(503, "SSO indisponible.")
        code_key = "youpii:sso:code:" + hashlib.sha256(body.code.encode()).hexdigest()
        try:
            raw = saved.redis.getdel(code_key)
        except Exception as err:  # Redis indisponible : ne jamais accepter sans consommation atomique.
            log.warning("échange SSO indisponible : %s", type(err).__name__)
            raise HTTPException(503, "Service de connexion temporairement indisponible.") from None
        if not raw:
            raise HTTPException(401, "Code invalide, expiré ou déjà utilisé.")
        try:
            payload = json.loads(raw)
            site_id, email = payload["site_id"], payload["email"]
            issued_at = int(payload["issued_at"])
        except (ValueError, TypeError, KeyError):
            raise HTTPException(401, "Code invalide.") from None
        if time.time() - issued_at > 60 or payload.get("consent") != POLICY_VERSION:
            raise HTTPException(401, "Code expiré.")
        site = OnlineSite.load(parcours.store(site_id).dir / "en_ligne.json")
        if (not site or "wordpress" not in site.etapes or not site.admin_secret
                or email != site.email_compte or comptes.account_of(site_id) != email
                or site_id not in (comptes.find(email) or {}).get("sites", [])
                or not offre.chat_editable(site_id)):
            raise HTTPException(403, "Accès au site révoqué ou non autorisé.")

        purge()
        session = ChatSession(
            id=secrets.token_urlsafe(24), interview=make_interview(), langue="fr",
            compte=email, emails_verifies=[email], site_id=site_id,
            consentement={"version": POLICY_VERSION, "date": time.strftime("%Y-%m-%d %H:%M:%S"),
                          "source": "wordpress-admin"},
        )
        sessions[session.id] = session
        open_site(session, site_id)
        session.say("youpii", "Vous êtes connecté depuis l’administration WordPress. Décrivez la modification souhaitée.")
        return {"id": session.id}

    def account_step(s: ChatSession, texte: str) -> None:
        """Vérification du compte avant l'entretien : question, e-mail, code, choix du site."""
        choice = langues.answer_key(texte, "oui", "non", "renvoyer", "autre_email", "sans_compte", "nouveau_site")
        if verification_first() and not s.compte and choice == "sans_compte":
            choice = "autre_email"  # vérification obligatoire : on redemande l'adresse
        if choice == "sans_compte" or (s.compte_etape == "question" and choice != "oui"):
            s.code = None
            begin_interview(s)
        elif choice in ("oui", "autre_email"):
            s.compte_etape, s.code = "email", None
            s.say("youpii", t(s, "quel_email"))
        elif s.compte_etape == "email":
            email = comptes.clean_email(texte)
            if not email:
                s.say("youpii", t(s, "email_invalide"))
                return
            ask_code(s, email)
        elif s.compte_etape == "code" and choice == "renvoyer":
            ask_code(s, s.code.email)
        elif s.compte_etape == "code":
            ok = s.code.check(texte)
            if ok is None:
                s.say("youpii", t(s, "code_expire"), choix=code_choices(s, "renvoyer", "autre_email", "sans_compte"))
            elif not ok:
                s.say("youpii", t(s, "code_faux"))
            else:
                if s.etat == "compte" and not per_email_day.allow(s.code.email):
                    # Début du chat : nombre de conversations par jour et par adresse borné.
                    s.code = None
                    s.tours = MAX_TURNS  # conversation fermée
                    s.say("youpii", t(s, "trop_conversations_email"))
                    return
                s.compte, s.code = s.code.email, None
                s.emails_verifies.append(s.compte)
                sites = [x for x in (comptes.find(s.compte) or {}).get("sites", [])
                         if parcours.store(x).latest()]
                if not sites:
                    s.say("youpii", t(s, "compte_ok"))
                    begin_interview(s)
                    return
                s.sites_proposes = {t(s, "modifier", site=site_label(x)): x for x in sites}
                s.compte_etape = "site"
                s.say("youpii", t(s, "compte_ok_choix"),
                      choix={"options": [*s.sites_proposes, t(s, "nouveau_site")], "multiple": False, "autre": False})
        elif s.compte_etape == "site":
            if langues.answer_key(texte, "btn_offre_pro"):
                say_pro_offer(s, choix={"options": [*s.sites_proposes, t(s, "nouveau_site")],
                                        "multiple": False, "autre": False})
            elif texte in s.sites_proposes and not offre.chat_editable(s.sites_proposes[texte]):
                # Site gratuit déjà en ligne : il se modifie dans WordPress, plus avec le chat.
                site_id = s.sites_proposes[texte]
                url = online_url(site_id)
                pay = {"payer": {"site": site_id, "texte": t(s, "btn_payer", prix=config.PRIX_AN), "etape": "domaine"}} \
                    if payable_site(s, site_id) else {}
                s.say("youpii", t(s, "site_gratuit_bloque", site=site_label(site_id), admin=url + "/wp-admin/",
                                  prix=config.PRIX_AN),
                      choix={"options": [t(s, "btn_offre_pro"), *s.sites_proposes, t(s, "nouveau_site")],
                             "multiple": False, "autre": False}, **pay)
            elif texte in s.sites_proposes:
                open_site(s, s.sites_proposes[texte])
            else:
                begin_interview(s)

    def go_online(s: ChatSession) -> None:
        s.etat = "apercu"
        s.say("etape", t(s, "prepare"))
        # Compte vérifié : le nouveau site va chez le même client ISPConfig que les autres.
        ispc = client_ispc(s.compte) if s.compte else ""
        extra = {"client_ispc": ispc} if ispc else {}
        if s.compte:
            extra["account_email"] = s.compte
        extra["session_verified"] = list(s.emails_verifies)
        if s.adresse:
            extra["sous_domaine"] = s.adresse
        from ..provision import AddressTaken

        result = None
        for attempt in (1, 2):  # un nouvel essai automatique : les étapes faites sont reprises
            try:
                result = parcours.go_online(s.site_id, progress=step(s), **extra)
                break
            except parcours.UnverifiedEmail:  # garde-fou : on (re)lance la vérification
                start_verification(s)
                return
            except AddressTaken:
                s.etat, s.publication_etape = "publication", "adresse"
                s.say("youpii", t(s, "pub_adresse_occupee", url=f"{s.adresse}.{base_domain()}"),
                      choix={"options": [f"{x}.{base_domain()}" for x in address_suggestions(s.adresse, s.site_id)],
                             "multiple": False, "autre": False})
                return
            except Exception as err:  # noqa: BLE001
                log.exception("mise en ligne de %s en échec (essai %s)", s.site_id, attempt)
                if attempt == 1:
                    s.say("etape", t(s, "pub_reessai"))
                    time.sleep(config.REESSAI_SECONDES)
                    continue
                alertes.capture(err)
                alert_owner(f"mise en ligne en échec : {s.site_id}",
                            f"Site : {s.site_id}\nAdresse : {s.adresse}.{base_domain()}\nCompte : {s.compte or '-'}\n"
                            f"Erreur : {type(err).__name__}: {err}\n\nReprise : youpii mettre-en-ligne {s.site_id}")
                s.say("youpii", t(s, "pub_echec", url=f"https://{s.adresse or parcours_slug(s.site_id)}.{base_domain()}"))
                return
        fin = record_free_period(s.site_id)
        paid = offre.read(s.site_id).get("formule") == offre.PAYANT
        email = s.compte  # toujours une adresse vérifiée
        if email:  # le client retrouvera ce site avec son e-mail
            comptes.add_site(email, s.site_id, getattr(result, "ispc_username", ""))
            if not paid:  # compté dans le quota de sites gratuits, même s'il est supprimé ensuite
                comptes.record_free_site(email, s.site_id)
            comptes.record_utm(email, s.site_id, read_utm(s.site_id) or s.utm)
        s.etat = "en_ligne"
        s.en_ligne = {"url": result.url, "admin": result.url + "/wp-admin/",
                      "utilisateur": result.admin_user, "mot_de_passe": result.admin_password}
        if paid:
            s.say("youpii", t(s, "bravo"), en_ligne=True)
            return
        s.en_ligne["gratuit_jusqu"] = fin
        s.say("youpii", t(s, "bravo") + "\n\n" + t(s, "gratuit_jusqu", fin=fin, prix=config.PRIX_AN)
              + "\n\n" + t(s, "gratuit_admin", prix=config.PRIX_AN), en_ligne=True)

    def start_publication(s: ChatSession) -> None:
        """Récapitulatif avant publication : adresse gratuite, durée, offre payante."""
        s.etat = "publication"
        online = online_url(s.site_id)
        if online and not offre.chat_editable(s.site_id):
            s.etat = "apercu"
            s.say("youpii", t(s, "site_gratuit_bloque", site=site_label(s.site_id), admin=online + "/wp-admin/",
                              prix=config.PRIX_AN), choix=radio(s, "btn_offre_pro"))
            return
        if online:
            s.publication_etape = "recap"
            s.say("youpii", t(s, "pub_maj", url=online), choix=radio(s, "btn_maj"))
            return
        domain = base_domain()
        reserved = partial_address(s.site_id, domain)
        if reserved:
            # Essai précédent inachevé : on garde la même adresse (et ce qui est déjà créé).
            s.adresse = reserved
            s.publication_etape = "recap"
            s.say("youpii", t(s, "pub_recap", mois=config.MOIS_GRATUITS, url=f"https://{s.adresse}.{domain}",
                              prix=config.PRIX_AN) + "\n\n" + t(s, "gratuit_admin", prix=config.PRIX_AN),
                  choix=radio(s, "btn_publier"))
            return
        if not s.adresse or not address_free(s.adresse, s.site_id):
            wanted = parcours_slug(s.site_id)
            s.adresse = wanted if address_free(wanted, s.site_id) else next(
                iter(address_suggestions(wanted, s.site_id)), wanted)
        s.publication_etape = "recap"
        s.say("youpii", t(s, "pub_recap", mois=config.MOIS_GRATUITS, url=f"https://{s.adresse}.{domain}",
                          prix=config.PRIX_AN)
              + "\n\n" + t(s, "gratuit_admin", prix=config.PRIX_AN),
              choix=radio(s, "btn_publier", "btn_autre_adresse"))

    def publication_step(s: ChatSession, texte: str) -> None:
        choice = langues.answer_key(texte, "btn_publier", "btn_maj", "btn_autre_adresse")
        domain = base_domain()
        if choice in ("btn_publier", "btn_maj"):
            s.publication_etape = ""
            if s.compte:
                go_online(s)
            else:
                # Adresse e-mail vérifiée obligatoire avant la mise en ligne : le site est rangé
                # dans le compte de cette adresse (nouveau ou existant), et le client ISPConfig
                # créé porte cette adresse.
                start_verification(s)
            return
        if choice == "btn_autre_adresse":
            s.publication_etape = "adresse"
            s.say("youpii", t(s, "pub_quelle_adresse", exemple=parcours_slug(s.site_id)))
            return
        # Adresse écrite par le client, ou suggestion choisie (« nom.domaine »).
        wanted = clean_address(texte, domain)
        if not wanted:
            s.say("youpii", t(s, "pub_adresse_invalide"))
            return
        if not address_free(wanted, s.site_id):
            s.say("youpii", t(s, "pub_adresse_prise", url=f"{wanted}.{domain}"),
                  choix={"options": [f"{x}.{domain}" for x in address_suggestions(wanted, s.site_id)],
                         "multiple": False, "autre": False})
            return
        s.adresse = wanted
        start_publication(s)

    def send_verification(s: ChatSession, email: str) -> None:
        """Code envoyé à coup sûr (même sans compte) : il faut prouver que l'adresse est à soi."""
        if not limiter.allow(email):
            s.compte_etape = "email"
            s.say("youpii", t(s, "trop_codes_verif"), choix=radio(s, "autre_email"))
            return
        send = mail if send_code else (lambda e, c: comptes.send_code_email(e, c, s.langue))
        s.code = comptes.new_code(email, True, send)
        s.compte_etape = "code"
        s.say("youpii", t(s, "verif_code_envoye", email=email, minutes=comptes.CODE_TTL // 60),
              choix=radio(s, "renvoyer", "autre_email"))

    def start_verification(s: ChatSession) -> None:
        if not accounts_on:  # envoi d'e-mails non configuré : aucune publication possible
            s.etat = "apercu"
            alert_owner(f"vérification e-mail impossible : {s.site_id}",
                        f"Site : {s.site_id}\nL'envoi d'e-mails (YOUPII_SMTP_*) n'est pas configuré : "
                        "le client ne peut pas vérifier son adresse ni publier.")
            s.say("youpii", t(s, "verif_indisponible"))
            return
        s.etat = "verification"
        email = brief_email(s.site_id)
        if email:
            send_verification(s, email)
        else:
            s.compte_etape = "email"
            s.say("youpii", t(s, "verif_quel_email"))

    def verification_step(s: ChatSession, texte: str) -> None:
        """Vérification de l'e-mail avant la mise en ligne. Pas d'échappatoire : sans adresse
        vérifiée, pas de mise en ligne (le client peut changer d'adresse ou redemander un code)."""
        choice = langues.answer_key(texte, "renvoyer", "autre_email")
        if choice == "autre_email":
            s.compte_etape, s.code = "email", None
            s.say("youpii", t(s, "verif_quel_email"))
        elif s.compte_etape == "email":
            email = comptes.clean_email(texte)
            if not email:
                s.say("youpii", t(s, "email_invalide"))
                return
            send_verification(s, email)
        elif choice == "renvoyer":
            send_verification(s, s.code.email)
        else:
            ok = s.code.check(texte)
            if ok is None:
                s.say("youpii", t(s, "code_expire"), choix=radio(s, "renvoyer", "autre_email"))
            elif not ok:
                s.say("youpii", t(s, "code_faux"))
            else:
                s.compte, s.code, s.compte_etape = s.code.email, None, ""
                s.emails_verifies.append(s.compte)
                s.say("youpii", t(s, "verif_ok"))
                go_online(s)

    # --- Paiement de l'offre Pro (FedaPay) ---------------------------------------------------

    @app.post("/api/sessions/{sid}/pro")
    def pro_order(sid: str, body: Payer):
        """Bouton « Payer l'offre Pro » : d'abord le choix du nom de domaine, dans la discussion."""
        s = get(sid)
        site_id = body.site.strip()
        if not payable_site(s, site_id):
            raise HTTPException(403, t(s, "paiement_indispo", contact=contact_text(s.langue)))
        if s.occupe:
            raise HTTPException(409, t(s, "occupe"))
        start_domain_choice(s, site_id)
        return {"ok": True}

    @app.post("/api/sessions/{sid}/payer")
    def pay(sid: str, body: Payer):
        s = get(sid)
        site_id = body.site.strip()
        if not payable_site(s, site_id):
            raise HTTPException(403, t(s, "paiement_indispo", contact=contact_text(s.langue)))
        order = s.pro
        if s.etat != "domaine" or order.get("site") != site_id or order.get("etape") != "paiement" \
                or not order.get("domaine"):
            raise HTTPException(409, t(s, "domaine_d_abord"))
        if s.paiements >= max(1, config.PAIEMENTS_PAR_CONVERSATION):
            raise HTTPException(429, t(s, "paiement_trop", contact=contact_text(s.langue)))
        s.paiements += 1
        retour = f"{chat_url()}/paiement/retour?langue={s.langue}"
        try:
            created = paiement.creer(site_id, s.compte, retour, domaine=order["domaine"],
                                     domaine_type=order.get("type", ""))
            if order.get("dispo"):
                paiement._note(created["id"], dispo=order["dispo"])
        except paiement.PaiementErreur as err:
            alert_owner("Paiement FedaPay impossible", f"Site : {site_id}\nErreur : {err}")
            raise HTTPException(503, t(s, "paiement_indispo", contact=contact_text(s.langue))) from None
        extra = {}
        if order.get("type") == "existant" and support_whatsapp:
            extra["whatsapp"] = {"texte": t(s, "wa_domaine", site=site_label(site_id), domaine=order["domaine"]),
                                 "bouton": t(s, "btn_wa_domaine")}
        s.say("youpii", t(s, "paiement_ouvert", montant=montant_text(), mois=config.PRO_MOIS, site=site_label(site_id)),
              **extra)
        return {"url": created["url"]}

    @app.post("/api/paiement/fedapay")
    async def fedapay_webhook(request: Request):
        raw = await request.body()
        if len(raw) > 200_000 or not paiement.signature_valide(
                raw, request.headers.get("x-fedapay-signature", ""), coffre.lire("YOUPII_FEDAPAY_WEBHOOK_SECRET")):
            raise HTTPException(400, "signature invalide")
        tx_id = paiement.transaction_du_webhook(raw)
        if tx_id is None:
            return {"ok": True}  # autre événement : rien à faire
        try:
            result = paiement.verifier(tx_id, apply_payment)
        except paiement.PaiementErreur as err:
            alert_owner("Paiement FedaPay à vérifier", f"Transaction {tx_id} : {err}")
            raise HTTPException(503, "à réessayer") from None
        return {"ok": True, "resultat": result}

    @app.get("/api/paiement/{tx}/statut")
    def payment_status(tx: str):
        """Pour l'événement Purchase du pixel : payé ou non, montant et devise. Rien d'autre."""
        known = paiement.lire(tx) if tx.isdigit() else None
        if not known or known.get("statut") != "applique":
            return {"paye": False}
        return {"paye": True, "valeur": known.get("montant", 0), "devise": known.get("devise", "XOF")}

    @app.get("/paiement/retour", response_class=HTMLResponse)
    def payment_return(id: str = "", langue: str = "fr"):
        """Retour du client après la page FedaPay : on relit la transaction, jamais la page."""
        lang = langues.langue(langue)
        key, site, fin, known = "paiement_attente", "", "", {}
        if id.isdigit() and paiement.lire(id):
            try:
                result = paiement.verifier(int(id), apply_payment)
            except paiement.PaiementErreur as err:
                alert_owner("Paiement FedaPay à vérifier", f"Transaction {id} : {err}")
                result = "en_attente"
            known = paiement.lire(id) or {}
            site = site_label(known.get("site", ""))
            fin = offre.read(known.get("site", "")).get("fin", "")
            key = {"paye": "paiement_recu", "deja": "paiement_recu", "echec": "paiement_echec"}.get(result, key)
        # Le chat enverra l'événement Purchase du pixel (après consentement), sans donnée personnelle.
        paid = f"&paye={int(id)}" if key == "paiement_recu" else ""
        import html as _html
        text = _html.escape(langues.chat_text(lang, key, site=site, fin=fin) if key == "paiement_recu"
                            else langues.chat_text(lang, key))
        title = _html.escape(langues.chat_text(lang, "paiement_titre"))
        back = _html.escape(langues.chat_text(lang, "paiement_retour"))
        wa = ""
        if key == "paiement_recu" and known.get("domaine_type") == "existant" and config.WHATSAPP_SUPPORT:
            # Domaine que le client a déjà : la configuration se fait avec l'équipe, sur WhatsApp.
            from urllib.parse import quote
            msg = langues.chat_text(lang, "wa_domaine", site=site, domaine=known.get("domaine", ""))
            wa = (f'<a style="background:#25d366" href="https://wa.me/{config.WHATSAPP_SUPPORT}?text={quote(msg)}">'
                  f'{_html.escape(langues.chat_text(lang, "btn_wa_domaine"))}</a> ')
        return (f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
                f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>'
                '<style>body{font-family:system-ui,sans-serif;max-width:560px;margin:60px auto;padding:0 20px;'
                'line-height:1.5;color:#1d2430}a{display:inline-block;margin-top:18px;padding:10px 18px;'
                'border-radius:8px;background:#1d2430;color:#fff;text-decoration:none}</style></head>'
                f'<body><h1>{title}</h1><p>{text}</p>{wa}<a href="/?langue={lang}{paid}">{back}</a></body></html>')

    # --- Pages -----------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def index():
        return (STATIC / "index.html").read_text(encoding="utf-8")

    @app.get("/privacy", response_class=HTMLResponse)
    @app.get("/politique-de-confidentialite", response_class=HTMLResponse)
    @app.get("/confidentialite", response_class=HTMLResponse)
    def privacy(langue: str = "fr"):
        return policy_html(langues.langue(langue))

    @app.get("/api/config")
    def web_config():
        return {"code_requis": bool(access_code), "mise_en_ligne_possible": parcours.online_ready(),
                "anti_robot": robot_site_key if robot_secret else "",
                "meta_pixel": config.META_PIXEL,
                # Noms des événements et valeur de l'offre Pro (aucune donnée personnelle).
                "paiement_en_ligne": paiement.actif(),
                "pixel": {"prefixe": config.PIXEL_PREFIXE, "pro_valeur": config.PRO_PRIX_VALEUR,
                          "devise": config.PIXEL_DEVISE},
                "offre": {"prix": config.PRIX_AN, "mois": config.MOIS_GRATUITS, "domaine": base_domain(),
                          "whatsapp": config.WHATSAPP_SUPPORT, "paiement": config.PAIEMENT_INFO}}

    # --- Cache des sites ---------------------------------------------------------------------

    purge_timers: dict[str, threading.Timer] = {}
    purge_lock = threading.Lock()

    def purge_later(site_id: str, site) -> None:
        """Regroupe les demandes : une rafale de modifications = un seul vidage, 10 s après."""
        def run():
            with purge_lock:
                purge_timers.pop(site_id, None)
            try:
                from types import SimpleNamespace

                from .. import provision

                # Seuls les réglages Cloudflare servent ici (pas besoin d'ISPConfig ni de SSH).
                cfg = SimpleNamespace(cf_token=coffre.lire("YOUPII_CF_TOKEN"),
                                      cf_zone_id=os.environ.get("YOUPII_CF_ZONE_ID", ""),
                                      domaine=base_domain())
                provision.purge_site(site, cfg)
            except Exception as err:  # noqa: BLE001
                log.exception("vidage du cache de %s en échec", site_id)
                alertes.report(err, f"Vidage du cache Cloudflare de {site_id} en échec.")

        with purge_lock:
            if site_id in purge_timers:
                return
            timer = threading.Timer(PURGE_DELAY, run)
            timer.daemon = True
            purge_timers[site_id] = timer
        timer.start()

    def purge_local_only() -> bool:
        from urllib.parse import urlparse

        return (urlparse(config.PURGE_URL).hostname or "") in ("127.0.0.1", "localhost", "::1")

    @app.post("/api/purge/{site_id}", status_code=204)
    async def purge_cache_request(site_id: str, request: Request) -> None:
        """Appelé par le thème WordPress quand le client modifie son site dans l'admin.
        Signature HMAC (clé propre au site, horodatage de moins de 5 minutes)."""
        import hashlib
        import hmac

        from ..provision import OnlineSite

        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", site_id):
            raise HTTPException(404)
        if purge_local_only() and (request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for")
                                   or (request.client and request.client.host not in ("127.0.0.1", "::1"))):
            # Les sites sont sur le même serveur : la demande arrive en direct, jamais par le
            # proxy public du chat. Rien à faire ici pour un visiteur d'Internet.
            raise HTTPException(404)
        try:
            body = await request.json()
            ts, sig = str(body["ts"]), str(body["sig"])
            fresh = abs(time.time() - int(ts)) < 300
        except Exception:  # noqa: BLE001
            raise HTTPException(400) from None
        site = OnlineSite.load(parcours.store(site_id).dir / "en_ligne.json")
        if not site or not site.purge_secret or not fresh:
            raise HTTPException(403)
        expected = hmac.new(site.purge_secret.encode(), ts.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            raise HTTPException(403)
        purge_later(site_id, site)

    # --- Conversation ----------------------------------------------------------------------

    @app.post("/api/sessions")
    def start(body: Start, request: Request):
        # Derrière Cloudflare, la vraie adresse du visiteur est dans CF-Connecting-IP.
        lang = langues.langue(body.langue)
        ip = (request.headers.get("cf-connecting-ip") or (request.client.host if request.client else ""))[:64]
        if access_code and not secrets.compare_digest(body.code.strip(), access_code):
            raise HTTPException(403, langues.chat_text(lang, "code_acces"))
        if not body.confidentialite:
            raise HTTPException(400, langues.chat_text(lang, "confidentialite"))
        if robot_secret and not is_human(robot_secret, body.robot, ip):
            raise HTTPException(403, langues.chat_text(lang, "robot"))
        if not per_ip.allow(ip) or not per_ip_day.allow(ip):
            raise HTTPException(429, langues.chat_text(lang, "trop_conversations"))
        if config.VERIFICATION_AVANT_CHAT and not accounts_on:
            # Vérification demandée mais envoi d'e-mails impossible : le chat ne démarre pas.
            raise HTTPException(503, langues.chat_text(lang, "verif_chat_indisponible"))
        try:
            budget.verifier(conversation=None, site="")
        except budget.BudgetDepasse:
            raise HTTPException(503, langues.chat_text(lang, "budget_jour")) from None
        purge()
        s = ChatSession(id=secrets.token_urlsafe(16), interview=make_interview(), langue=lang,
                        consentement={"version": POLICY_VERSION, "date": time.strftime("%Y-%m-%d %H:%M:%S")},
                        utm=clean_utm(body.utm))
        sessions[s.id] = s
        if verification_first():
            # Adresse e-mail vérifiée par code avant tout échange avec l'IA (quotas par client).
            s.etat, s.compte_etape = "compte", "email"
            s.say("youpii", t(s, "verif_avant_chat"))
        elif accounts_on:
            # Avant l'entretien : le client a-t-il déjà un compte ?
            s.etat, s.compte_etape = "compte", "question"
            s.say("youpii", t(s, "compte_question"), choix=radio(s, "oui", "non"))
        else:
            background(s, lambda: begin_interview(s))
        return {"id": s.id}

    @app.post("/api/sessions/{sid}/langue")
    def set_language(sid: str, body: Lang):
        get(sid).langue = langues.langue(body.langue)
        return {"ok": True}

    @app.get("/api/sessions/{sid}")
    def state(sid: str, apres: int = 0):
        return get(sid).public(max(apres, 0))

    @app.post("/api/sessions/{sid}/messages")
    def message(sid: str, body: Say):
        s = get(sid)
        if s.etat == "en_ligne":
            raise HTTPException(400, t(s, "deja_en_ligne"))
        if s.tours >= MAX_TURNS:
            raise HTTPException(429, t(s, "limite"))
        texte = body.texte.strip()

        def job():
            s.tours += 1
            if s.etat == "compte":
                account_step(s, texte)
            elif s.etat == "verification":
                verification_step(s, texte)
            elif s.etat == "emails":
                emails_step(s, texte)
            elif s.etat == "domaine":
                domain_step(s, texte)
            elif s.etat == "entretien":
                budget.verifier()
                turn = s.interview.send(texte)
                say_turn(s, turn)
                if turn.brief:
                    build(s, turn.brief)
            elif s.etat == "publication" and (
                    s.publication_etape == "adresse"
                    or langues.answer_key(texte, "btn_publier", "btn_maj", "btn_autre_adresse")
                    or (len(texte.split()) == 1 and "." in texte)):
                publication_step(s, texte)
            else:
                # Hors des boutons du récapitulatif : retour à l'aperçu (question, correction...).
                s.etat, s.publication_etape = "apercu", ""
                if langues.answer_key(texte, "btn_offre_pro"):
                    say_pro_offer(s)
                    return
                if langues.answer_key(texte, "btn_emails"):
                    emails_menu(s)
                    return
                budget.verifier()
                intent = classify(texte, offer_text(s.langue))
                if intent.intention == "hors_sujet":
                    s.hors_sujet += 1
                    if s.hors_sujet >= max(1, config.HORS_SUJET_MAX):
                        s.say("youpii", t(s, "hors_sujet_fin"))
                        s.tours = MAX_TURNS  # conversation fermée
                    else:
                        s.say("youpii", t(s, "hors_sujet"))
                    return
                if intent.intention == "emails":
                    emails_menu(s)
                    return
                if intent.intention == "publication":
                    if not parcours.online_ready():
                        s.say("youpii", t(s, "pas_configure"))
                    else:
                        start_publication(s)
                elif intent.intention != "modification" and intent.reponse.strip():
                    s.say("youpii", intent.reponse.strip(), aide=bool(support_whatsapp))
                else:
                    if (s.compte and config.MODIFICATIONS_MOIS > 0
                            and comptes.modifications_this_month(s.compte) >= config.MODIFICATIONS_MOIS):
                        s.say("youpii", t(s, "modifs_epuisees", max=config.MODIFICATIONS_MOIS),
                              aide=bool(support_whatsapp))
                        return
                    before = s.version
                    s.version, _ = parcours.edit(s.site_id, texte, progress=step(s))
                    if s.version == before:
                        s.say("youpii", t(s, "edit_aucun"))
                    else:
                        if s.compte:
                            comptes.count_modification(s.compte)
                        s.say("youpii", t(s, "modif_faite", version=s.version), apercu=True)

        if s.occupe:
            raise HTTPException(409, t(s, "occupe"))
        # Code de vérification : jamais affiché en clair dans l'historique de la conversation.
        is_code = s.compte_etape == "code" and s.etat in ("compte", "verification") and re.fullmatch(r"\d{4,8}", texte)
        s.say("client", "••••••" if is_code else texte)
        background(s, job)
        return {"ok": True}

    @app.post("/api/sessions/{sid}/annuler")
    def undo(sid: str):
        s = get(sid)
        if s.etat != "apercu":
            raise HTTPException(400, t(s, "rien_annuler"))

        def job():
            s.version, _ = parcours.store(s.site_id).rollback()
            s.say("youpii", t(s, "annule"), apercu=True)

        background(s, job)
        return {"ok": True}

    @app.post("/api/sessions/{sid}/mettre-en-ligne")
    def publish(sid: str):
        s = get(sid)
        if s.etat not in ("apercu", "publication"):
            raise HTTPException(400, t(s, "pas_pret"))
        if not parcours.online_ready():
            raise HTTPException(503, t(s, "pas_configure"))
        s.say("client", t(s, "je_publie"))
        background(s, lambda: start_publication(s))
        return {"ok": True}

    # --- Aperçu ----------------------------------------------------------------------------

    @app.get("/apercu/{sid}/{slug}", response_class=HTMLResponse)
    def preview(sid: str, slug: str):
        from ..preview import preview_pages

        s = get(sid)
        latest = parcours.store(s.site_id).latest() if s.site_id else None
        if not latest:
            raise HTTPException(404, "Pas encore d'aperçu.")

        def image_url(path: str) -> str:
            return path if is_remote(path) else f"/apercu/{sid}/medias/{Path(path).name}"

        pages = preview_pages(latest[1], page_href=lambda sl: f"/apercu/{sid}/{sl}", image_url=image_url)
        if slug not in pages:
            raise HTTPException(404, "Page introuvable.")
        return pages[slug]

    @app.get("/apercu/{sid}/medias/{name}")
    def media(sid: str, name: str):
        s = get(sid)
        if not s.site_id or not re.fullmatch(r"[\w.-]+", name) or name.startswith("."):
            raise HTTPException(404)
        path = parcours.store(s.site_id).dir / "medias" / name
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path)

    return app


def serve(host: str = "", port: int = 0) -> None:
    host, port = host or config.WEB_HOTE, port or config.WEB_PORT
    import uvicorn

    alertes.init_sentry()
    from ..provision import ProvisionError, clean_domain

    try:
        clean_domain(os.environ.get("YOUPII_DOMAINE", ""))
    except ProvisionError as err:
        log.error("%s", err)
        alertes.alert("Youpi ne démarre pas : YOUPII_DOMAINE", f"{err}. Corriger /etc/youpii.env puis "
                      "« docker restart youpii ».", key="domaine-invalide")
        raise SystemExit(f"YOUPII_DOMAINE absent ou invalide : {err}")
    if config.VERIFICATION_AVANT_CHAT and not comptes.mail_ready():
        alertes.alert("Youpi : vérification des e-mails impossible",
                      "YOUPII_VERIFICATION_AVANT_CHAT=1 mais l'envoi d'e-mails (YOUPII_SMTP_*) n'est pas réglé : "
                      "aucune conversation ne peut démarrer.", key="verification-smtp")
    absents = [n for n in ("ANTHROPIC_API_KEY", "YOUPII_ISPC_PASSWORD", "YOUPII_CF_TOKEN") if not coffre.lire(n)]
    if absents:
        # Ex. service youpi-secrets en échec au démarrage du serveur : le chat ne peut pas travailler.
        log.error("secrets absents : %s", ", ".join(absents))
        alertes.alert("Youpi démarre sans ses secrets",
                      f"Secrets absents : {', '.join(absents)}. Vérifier « systemctl status youpi-secrets » "
                      "et « youpi-secret », puis « docker restart youpii ».", key="secrets-absents")
    # Un seul processus : les conversations en cours sont gardées en mémoire.
    # Derrière le proxy (Apache/Nginx) local, on fait confiance à ses en-têtes X-Forwarded-*.
    uvicorn.run(create_app(), host=host, port=port, proxy_headers=True, forwarded_allow_ips="127.0.0.1")
