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

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from .. import parcours
from ..plan import is_remote

log = logging.getLogger("youpii.web")
STATIC = Path(__file__).resolve().parent / "static"

MAX_TEXT = 2000  # caractères par message
MAX_TURNS = 80  # messages du client par session (le coût de l'API reste borné)
SESSION_TTL = 24 * 3600


@dataclass
class ChatSession:
    id: str
    interview: object = None
    etat: str = "entretien"  # entretien, apercu, en_ligne
    occupe: bool = False
    messages: list[dict] = field(default_factory=list)
    site_id: str = ""
    version: int = 0
    en_ligne: dict | None = None
    tours: int = 0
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
        }


class Start(BaseModel):
    code: str = ""


class Say(BaseModel):
    texte: str = Field(min_length=1, max_length=MAX_TEXT)


def say_turn(s: ChatSession, turn) -> None:
    """Message de Youpii, avec cases à cocher ou boutons radio s'il propose des choix."""
    choix = getattr(turn, "choix", None)
    if choix:
        s.say("youpii", turn.reply, choix={"options": choix.options, "multiple": choix.multiple, "autre": choix.autre})
    else:
        s.say("youpii", turn.reply)


def friendly(err: Exception) -> str:
    log.exception("étape en échec", exc_info=err)
    return f"Désolé, un problème est survenu : {err}. Vous pouvez réessayer."


def create_app(interview_factory: Callable[[], object] | None = None) -> FastAPI:
    """`interview_factory` permet aux tests de fournir un faux entretien."""
    from ..ai import Interview

    make_interview = interview_factory or Interview
    sessions: dict[str, ChatSession] = {}
    access_code = os.environ.get("YOUPII_WEB_CODE", "")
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

    # --- Pages -----------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def index():
        return (STATIC / "index.html").read_text(encoding="utf-8")

    @app.get("/api/config")
    def web_config():
        return {"code_requis": bool(access_code), "mise_en_ligne_possible": parcours.online_ready()}

    # --- Conversation ----------------------------------------------------------------------

    @app.post("/api/sessions")
    def start(body: Start):
        if access_code and not secrets.compare_digest(body.code.strip(), access_code):
            raise HTTPException(403, "Code d'accès incorrect.")
        now = time.time()
        for sid in [k for k, v in sessions.items() if now - v.vu > SESSION_TTL and not v.occupe]:
            sessions.pop(sid, None)
        s = ChatSession(id=secrets.token_urlsafe(16), interview=make_interview())
        sessions[s.id] = s

        def hello():
            say_turn(s, s.interview.send("Bonjour, je veux créer mon site."))

        background(s, hello)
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
            if s.etat == "entretien":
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
            result = parcours.go_online(s.site_id, progress=step(s))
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
