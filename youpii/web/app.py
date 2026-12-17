"""Interface web du chat Youpii.

    youpii web                      # puis ouvrir http://127.0.0.1:8000

Parcours : discussion (entretien) -> génération -> aperçu et corrections -> mise en ligne.
Les longues étapes tournent en arrière-plan ; la page interroge /api/sessions/<id> pour
afficher les nouveaux messages.
"""

from __future__ import annotations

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

from .. import comptes, parcours
from ..plan import is_remote

log = logging.getLogger("youpii.web")
STATIC = Path(__file__).resolve().parent / "static"

MAX_TEXT = 2000  # caractères par message
MAX_TURNS = 80  # messages du client par session (le coût de l'API reste borné)
SESSION_TTL = 24 * 3600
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
        log.warning("vérification anti-robot impossible : %s", err)
        return False


class IpLimiter:
    """Au plus `limit` nouvelles conversations par adresse IP et par heure."""

    def __init__(self, limit: int):
        self.limit, self.seen = limit, {}
        self.lock = threading.Lock()

    def allow(self, ip: str) -> bool:
        now = time.time()
        with self.lock:
            if len(self.seen) > 10_000:  # ménage
                self.seen = {k: v for k, v in self.seen.items() if v and now - v[-1] < 3600}
            recent = [t for t in self.seen.get(ip, []) if now - t < 3600]
            ok = len(recent) < self.limit
            self.seen[ip] = recent + [now] if ok else recent
            return ok


@dataclass
class ChatSession:
    id: str
    interview: object = None
    etat: str = "entretien"  # compte, entretien, apercu, en_ligne
    occupe: bool = False
    messages: list[dict] = field(default_factory=list)
    site_id: str = ""
    version: int = 0
    en_ligne: dict | None = None
    tours: int = 0
    # Compte : e-mail vérifié par code, étape de la vérification, sites proposés au client.
    compte: str = ""
    compte_etape: str = ""  # question, email, code, site
    code: object = None
    sites_proposes: dict = field(default_factory=dict)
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
        }


class Start(BaseModel):
    code: str = ""
    robot: str = Field(default="", max_length=2048)  # jeton Cloudflare Turnstile


class Say(BaseModel):
    texte: str = Field(min_length=1, max_length=MAX_TEXT)


def say_turn(s: ChatSession, turn) -> None:
    """Message de Youpii, avec cases à cocher ou boutons radio s'il propose des choix."""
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


def friendly(err: Exception) -> str:
    log.exception("étape en échec", exc_info=err)
    return f"Désolé, un problème est survenu : {err}. Vous pouvez réessayer."


# Réponses aux questions sur le compte (boutons radio)
OUI, NON = "Oui, j'ai déjà un compte", "Non, c'est ma première fois"
RENVOYER, AUTRE_EMAIL, SANS_COMPTE = "Renvoyer le code", "Utiliser une autre adresse", "Continuer sans compte"
NOUVEAU_SITE = "Créer un nouveau site"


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
               check_robot: Callable[[str, str, str], bool] | None = None) -> FastAPI:
    """`interview_factory`, `send_code` et `check_robot` permettent aux tests de simuler
    l'entretien, l'e-mail et la vérification anti-robot."""
    from ..ai import Interview

    make_interview = interview_factory or Interview
    mail = send_code or comptes.send_code_email
    accounts_on = send_code is not None or comptes.mail_ready()
    limiter = comptes.CodeLimiter()
    sessions: dict[str, ChatSession] = {}
    access_code = os.environ.get("YOUPII_WEB_CODE", "")
    robot_site_key = os.environ.get("YOUPII_TURNSTILE_SITE", "")
    robot_secret = os.environ.get("YOUPII_TURNSTILE_SECRET", "")
    is_human = check_robot or turnstile_check
    per_ip = IpLimiter(int(os.environ.get("YOUPII_CONVERSATIONS_PAR_HEURE", "20")))
    app = FastAPI(title="Youpii", docs_url=None, redoc_url=None)

    def get(sid: str) -> ChatSession:
        s = sessions.get(sid)
        if not s:
            raise HTTPException(404, "Conversation introuvable. Recommencez.")
        s.vu = time.time()
        return s

    def background(s: ChatSession, job: Callable[[], None]) -> None:
        """Lance une étape longue ; un seul travail à la fois par conversation."""
        with s.lock:
            if s.occupe:
                raise HTTPException(409, "Youpii travaille encore, patientez un instant.")
            s.occupe = True

        def run():
            try:
                job()
            except Exception as err:  # noqa: BLE001 - on prévient le client au lieu de planter
                s.say("erreur", friendly(err))
            finally:
                s.occupe = False

        threading.Thread(target=run, daemon=True).start()

    def step(s: ChatSession) -> Callable[[str], None]:
        return lambda texte: s.say("etape", texte)

    def build(s: ChatSession, brief) -> None:
        s.site_id = parcours.reserve_site_id(brief.nom)
        s.version, plan = parcours.generate(brief, s.site_id, progress=step(s))
        s.etat = "apercu"
        message = ("Voici votre site ! Parcourez-le dans l'aperçu. Dites-moi ce que vous voulez changer "
                   "(une couleur, un texte, une photo, une page...), ou mettez-le en ligne quand il vous plaît.")
        if plan.a_completer:
            message += "\n\nÀ compléter de votre côté :\n" + "\n".join(f"- {x}" for x in plan.a_completer)
        s.say("youpii", message, apercu=True)

    def begin_interview(s: ChatSession, hello: str = "Bonjour, je veux créer mon site.") -> None:
        s.etat, s.compte_etape = "entretien", ""
        if s.compte:
            hello += f" Mon adresse e-mail : {s.compte}."
        say_turn(s, s.interview.send(hello))

    def ask_code(s: ChatSession, email: str) -> None:
        if not limiter.allow(email):
            s.say("youpii", "Trop de codes demandés pour cette adresse. Réessayez dans une heure, "
                            "ou continuez sans compte.",
                  choix={"options": [AUTRE_EMAIL, SANS_COMPTE], "multiple": False, "autre": False})
            return
        s.code = comptes.new_code(email, comptes.find(email) is not None, mail)
        s.compte_etape = "code"
        s.say("youpii", f"Si un compte existe pour **{email}**, je viens d'y envoyer un code à 6 chiffres "
                        f"(pensez aux courriers indésirables). Tapez-le ici. Il est valable "
                        f"{comptes.CODE_TTL // 60} minutes.",
              choix={"options": [RENVOYER, AUTRE_EMAIL, SANS_COMPTE], "multiple": False, "autre": False})

    def open_site(s: ChatSession, site_id: str) -> None:
        import json

        latest = parcours.store(site_id).latest()
        if not latest:
            raise ValueError("ce site n'a pas encore de version")
        s.site_id, s.version, s.etat, s.compte_etape = site_id, latest[0], "apercu", ""
        message = f"Voici « {site_label(site_id)} ». Dites-moi ce que vous voulez changer."
        state = parcours.store(site_id).dir / "en_ligne.json"
        if state.exists():
            url = json.loads(state.read_text(encoding="utf-8")).get("url", "")
            message += (f" Le site en ligne ({url}) sera mis à jour quand vous cliquerez sur "
                        "« Mettre mon site en ligne ».")
        s.say("youpii", message, apercu=True)

    def account_step(s: ChatSession, texte: str) -> None:
        """Vérification du compte avant l'entretien : question, e-mail, code, choix du site."""
        if texte == SANS_COMPTE or (s.compte_etape == "question" and texte != OUI):
            s.code = None
            begin_interview(s)
        elif texte == OUI or texte == AUTRE_EMAIL:
            s.compte_etape, s.code = "email", None
            s.say("youpii", "Quelle est l'adresse e-mail de votre compte ?")
        elif s.compte_etape == "email":
            email = comptes.clean_email(texte)
            if not email:
                s.say("youpii", "Cette adresse ne semble pas valide. Pouvez-vous la retaper ?")
                return
            ask_code(s, email)
        elif s.compte_etape == "code" and texte == RENVOYER:
            ask_code(s, s.code.email)
        elif s.compte_etape == "code":
            ok = s.code.check(texte)
            if ok is None:
                s.say("youpii", "Ce code n'est plus valable. Je peux vous en envoyer un nouveau.",
                      choix={"options": [RENVOYER, AUTRE_EMAIL, SANS_COMPTE], "multiple": False, "autre": False})
            elif not ok:
                s.say("youpii", "Ce code ne correspond pas. Vérifiez-le et retapez-le.")
            else:
                s.compte, s.code = s.code.email, None
                sites = [x for x in (comptes.find(s.compte) or {}).get("sites", [])
                         if parcours.store(x).latest()]
                if not sites:
                    s.say("youpii", "Merci, votre compte est vérifié !")
                    begin_interview(s)
                    return
                s.sites_proposes = {f"Modifier {site_label(x)}": x for x in sites}
                s.compte_etape = "site"
                s.say("youpii", "Merci, votre compte est vérifié ! Que voulez-vous faire ?",
                      choix={"options": [*s.sites_proposes, NOUVEAU_SITE], "multiple": False, "autre": False})
        elif s.compte_etape == "site":
            if texte in s.sites_proposes:
                open_site(s, s.sites_proposes[texte])
            else:
                begin_interview(s)

    # --- Pages -----------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def index():
        return (STATIC / "index.html").read_text(encoding="utf-8")

    @app.get("/api/config")
    def web_config():
        return {"code_requis": bool(access_code), "mise_en_ligne_possible": parcours.online_ready(),
                "anti_robot": robot_site_key if robot_secret else ""}

    # --- Conversation ----------------------------------------------------------------------

    @app.post("/api/sessions")
    def start(body: Start, request: Request):
        # Derrière Cloudflare, la vraie adresse du visiteur est dans CF-Connecting-IP.
        ip = (request.headers.get("cf-connecting-ip") or (request.client.host if request.client else ""))[:64]
        if access_code and not secrets.compare_digest(body.code.strip(), access_code):
            raise HTTPException(403, "Code d'accès incorrect.")
        if robot_secret and not is_human(robot_secret, body.robot, ip):
            raise HTTPException(403, "La vérification anti-robot a échoué. Réessayez.")
        if not per_ip.allow(ip):
            raise HTTPException(429, "Trop de conversations ouvertes depuis votre connexion. Réessayez dans une heure.")
        now = time.time()
        for sid in [k for k, v in sessions.items() if now - v.vu > SESSION_TTL and not v.occupe]:
            sessions.pop(sid, None)
        s = ChatSession(id=secrets.token_urlsafe(16), interview=make_interview())
        sessions[s.id] = s
        if accounts_on:
            # Avant l'entretien : le client a-t-il déjà un compte ?
            s.etat, s.compte_etape = "compte", "question"
            s.say("youpii", "Bonjour, je suis Youpii ! Avez-vous déjà un compte chez nous ?",
                  choix={"options": [OUI, NON], "multiple": False, "autre": False})
        else:
            background(s, lambda: begin_interview(s))
        return {"id": s.id}

    @app.get("/api/sessions/{sid}")
    def state(sid: str, apres: int = 0):
        return get(sid).public(max(apres, 0))

    @app.post("/api/sessions/{sid}/messages")
    def message(sid: str, body: Say):
        s = get(sid)
        if s.etat == "en_ligne":
            raise HTTPException(400, "Votre site est en ligne. Ouvrez une nouvelle conversation pour un autre site.")
        if s.tours >= MAX_TURNS:
            raise HTTPException(429, "Cette conversation a atteint sa limite de messages.")
        texte = body.texte.strip()

        def job():
            s.tours += 1
            if s.etat == "compte":
                account_step(s, texte)
            elif s.etat == "entretien":
                turn = s.interview.send(texte)
                say_turn(s, turn)
                if turn.brief:
                    build(s, turn.brief)
            else:
                s.version, _ = parcours.edit(s.site_id, texte, progress=step(s))
                s.say("youpii", f"C'est fait (version {s.version}). Autre chose à changer ?", apercu=True)

        if s.occupe:
            raise HTTPException(409, "Youpii travaille encore, patientez un instant.")
        s.say("client", texte)
        background(s, job)
        return {"ok": True}

    @app.post("/api/sessions/{sid}/annuler")
    def undo(sid: str):
        s = get(sid)
        if s.etat != "apercu":
            raise HTTPException(400, "Rien à annuler pour l'instant.")

        def job():
            s.version, _ = parcours.store(s.site_id).rollback()
            s.say("youpii", "J'ai remis la version précédente de votre site.", apercu=True)

        background(s, job)
        return {"ok": True}

    @app.post("/api/sessions/{sid}/mettre-en-ligne")
    def publish(sid: str):
        s = get(sid)
        if s.etat != "apercu":
            raise HTTPException(400, "Votre site n'est pas encore prêt.")
        if not parcours.online_ready():
            raise HTTPException(503, "La mise en ligne n'est pas encore configurée sur ce serveur.")
        s.say("client", "Je mets mon site en ligne !")

        def job():
            s.say("etape", "Je prépare votre hébergement, cela prend quelques minutes...")
            # Compte vérifié : le nouveau site va chez le même client ISPConfig que les autres.
            ispc = client_ispc(s.compte) if s.compte else ""
            result = parcours.go_online(s.site_id, progress=step(s), **({"client_ispc": ispc} if ispc else {}))
            email = s.compte or brief_email(s.site_id)
            if email:  # le client retrouvera ce site avec son e-mail
                comptes.add_site(email, s.site_id, getattr(result, "ispc_username", ""))
            s.etat = "en_ligne"
            s.en_ligne = {"url": result.url, "admin": result.url + "/wp-admin/",
                          "utilisateur": result.admin_user, "mot_de_passe": result.admin_password}
            s.say("youpii", "Félicitations, votre site est en ligne !", en_ligne=True)

        background(s, job)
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


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    # Un seul processus : les conversations en cours sont gardées en mémoire.
    # Derrière le proxy (Apache/Nginx) local, on fait confiance à ses en-têtes X-Forwarded-*.
    uvicorn.run(create_app(), host=host, port=port, proxy_headers=True, forwarded_allow_ips="127.0.0.1")
