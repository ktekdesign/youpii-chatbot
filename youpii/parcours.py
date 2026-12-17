"""Les grandes étapes du parcours client, communes à la ligne de commande et à l'interface web.

Chaque fonction prend `progress(message)` pour dire au client ce qui se passe.
"""

from __future__ import annotations

import logging
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import httpx

from . import config
from .plan import Brief, SitePlan
from .preview import THEME_DIR
from .versions import VersionStore

Progress = Callable[[str], None]

_reserve_lock = threading.Lock()

log = logging.getLogger("youpii.parcours")


def store(site_id: str) -> VersionStore:
    return VersionStore(config.VERSIONS_DIR, site_id)


def reserve_site_id(name: str) -> str:
    """Identifiant libre pour un nouveau site : « studio-lagune », sinon « studio-lagune-2 »..."""
    from .provision import slugify

    base = slugify(name)
    root = Path(config.VERSIONS_DIR)
    with _reserve_lock:
        for i in range(1, 1000):
            candidate = base if i == 1 else f"{base}-{i}"
            try:
                (root / candidate).mkdir(parents=True)
                return candidate
            except FileExistsError:
                continue
    raise ValueError("aucun identifiant libre")


def write_theme_zip(target: Path) -> Path:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(THEME_DIR.rglob("*")):
            if file.is_file():
                zf.write(file, f"youpii/{file.relative_to(THEME_DIR).as_posix()}")
    return target


def generate(brief: Brief, site_id: str, progress: Progress = print) -> tuple[int, SitePlan]:
    """Brief -> plan complet avec photos, enregistré comme nouvelle version."""
    from .ai import analyze_reference, choose_photo, generate_plan
    from .images import fill_stock_images, provider_name

    st = store(site_id)
    (st.dir / "brief.json").write_text(brief.model_dump_json(indent=2), encoding="utf-8")
    design = None
    if brief.site_reference.strip():
        progress(f"J'étudie le style de {brief.site_reference.strip()}...")
        design = analyze_reference(brief.site_reference.strip())
        if design is None:
            progress("Je n'ai pas pu ouvrir ce site : je compose un style adapté à votre activité.")
    progress("J'écris les textes et je compose vos pages...")
    plan = generate_plan(brief, design=design)
    if design is None:
        diversify(plan.style, site_id)
    if provider_name():
        progress("Je choisis des photos adaptées à chaque section...")
        fill_stock_images(plan, st.dir / "medias", choose=choose_photo, context=brief.activite)
    keep_safe_images(plan, st.dir / "medias")
    return st.save(plan), plan


# Variantes tirées au hasard quand l'IA a laissé la valeur par défaut : deux sites du même
# secteur ne se ressemblent plus. Couleurs, polices, ambiance et en-tête clair/sombre restent
# ceux choisis par l'IA.
VARIANTES = {
    "entete_disposition": ("classique", ["classique", "centre", "capsule"]),
    "separateurs": ("aucun", ["aucun", "biais", "arrondi"]),
    "rythme": ("normal", ["normal", "aere", "compact"]),
    "cartes": ("ombre", ["ombre", "bordure", "teinte"]),
    "boutons": ("degrade", ["degrade", "plein"]),
    "accroche": ("photo", ["photo", "centre", "partage"]),
    "articles": ("cartes", ["cartes", "liste"]),
}


def diversify(style, seed: str) -> None:
    """Complète le style avec des variantes tirées au sort (graine = identifiant du site :
    même site, même tirage)."""
    import random

    rng = random.Random(f"youpii-style-{seed}")
    for field, (default, choices) in VARIANTES.items():
        pick = rng.choice(choices)
        if getattr(style, field) == default:
            setattr(style, field, pick)


def keep_safe_images(plan: SitePlan, media_dir: Path) -> None:
    """Photos : adresse web, ou fichier du dossier medias de CE site. Tout autre chemin
    (écrit par l'IA, éventuellement sur demande malveillante) est retiré."""
    from .plan import is_remote, iter_images

    root = Path(media_dir).resolve()
    for img in iter_images(plan):
        if img.url and not is_remote(img.url) and not Path(img.url).resolve().is_relative_to(root):
            img.url = ""


def edit(site_id: str, request: str, progress: Progress = print) -> tuple[int, SitePlan]:
    """Applique une demande de correction du client et complète les nouvelles photos."""
    from .ai import choose_photo, edit_plan
    from .images import fill_stock_images, provider_name

    st = store(site_id)
    latest = st.latest()
    if not latest:
        raise ValueError("aucun site à modifier")
    progress("Je modifie votre site...")
    plan = edit_plan(latest[1], request)
    if plan == latest[1]:
        return latest  # rien n'a changé : pas de nouvelle version vide
    if provider_name():
        brief_path = st.dir / "brief.json"
        activity = Brief.model_validate_json(brief_path.read_text(encoding="utf-8")).activite if brief_path.exists() else ""
        fill_stock_images(plan, st.dir / "medias", choose=choose_photo, context=activity)
    keep_safe_images(plan, st.dir / "medias")
    return st.save(plan), plan


def wait_online(url: str, attempts: int = 30, delay: float = 10) -> None:
    """Attend que le nouveau site réponde (DNS Cloudflare et tâches ISPConfig)."""
    last, ok = "", 0
    for i in range(attempts):
        try:
            r = httpx.get(url.rstrip("/") + "/wp-json/", timeout=20, follow_redirects=True)
            if r.status_code == 200:
                ok += 1
                if ok >= 3:  # plusieurs réponses de suite : le réglage Cloudflare est bien propagé
                    return
                time.sleep(2)
                continue
            ok, last = 0, f"HTTP {r.status_code} sur {r.url}"
        except httpx.HTTPError as err:
            ok, last = 0, f"{type(err).__name__} : {err}"
        if i < attempts - 1:
            time.sleep(delay)
    raise ValueError(f"le site {url} ne répond pas encore (dernière réponse : {last}). Réessayez dans quelques minutes.")


def online_ready() -> bool:
    """Vrai si les réglages de mise en ligne (ISPConfig, Cloudflare...) sont présents."""
    from .provision import ProvisionConfig, ProvisionError

    try:
        ProvisionConfig.from_env()
        return True
    except ProvisionError:
        return False


@dataclass
class OnlineResult:
    url: str
    version: int
    admin_user: str
    admin_password: str
    state_file: Path
    ispc_username: str = ""


class UnverifiedEmail(ValueError):
    """Publication refusée : aucune adresse e-mail vérifiée pour ce site."""


def verified_email(site_id: str, brief: Brief, account_email: str = "",
                   session_verified: Iterable[str] = ()) -> str:
    """E-mail du client pour ISPConfig et WordPress, par ordre de priorité :
    1. le compte vérifié (session du chat, ou compte qui contient déjà ce site) ;
    2. l'e-mail du brief, SEULEMENT s'il a été vérifié par code dans la session du chat.
    Sinon "" : la publication est refusée."""
    from . import comptes

    first = comptes.clean_email(account_email or "") or comptes.account_of(site_id)
    if first:
        return first
    brief_email = comptes.clean_email(brief.coordonnees.email or "")
    verified = {comptes.clean_email(e) for e in session_verified}
    return brief_email if brief_email and brief_email in verified else ""


def go_online(site_id: str, progress: Progress = print, sous_domaine: str | None = None,
              brief_path: Path | None = None, client_ispc: str = "",
              account_email: str = "", session_verified: Iterable[str] = ()) -> OnlineResult:
    """Crée tout sur le VPS (Cloudflare, ISPConfig, WordPress) puis publie la dernière version.

    `client_ispc` : identifiant ISPConfig du client qui a déjà un site (même compte) ; le
    nouveau site est alors rangé chez lui au lieu de créer un client de plus."""
    from . import wordpress
    from .provision import OnlineSite, ProvisionConfig, ProvisionError, Provisioner, new_site, purge_site, slugify

    st = store(site_id)
    brief_path = brief_path or st.dir / "brief.json"
    if not brief_path.exists():
        raise ValueError(f"brief introuvable ({brief_path})")
    brief = Brief.model_validate_json(brief_path.read_text(encoding="utf-8"))
    latest = st.latest()
    if not latest:
        raise ValueError(f"aucune version pour « {site_id} »")
    number, plan = latest
    cfg = ProvisionConfig.from_env()

    state_path = st.dir / "en_ligne.json"
    site = OnlineSite.load(state_path)
    if site and not site.etapes and not site.domain.endswith("." + cfg.domaine):
        site = None  # essai précédent avec un mauvais domaine, rien n'a été créé : on repart de zéro
    if not site:
        site = new_site(slugify(sous_domaine or site_id), cfg.domaine)
        if client_ispc:  # client du compte vérifié : seul cas où l'on range chez un client existant
            site.ispc_username, site.client_existant = client_ispc, True
    site.site_id = site_id
    site.email_compte = verified_email(site_id, brief, account_email, session_verified) or site.email_compte
    if not site.email_compte:
        raise UnverifiedEmail("Aucune adresse e-mail vérifiée pour ce site : la publication est refusée. "
                              "Le client doit vérifier son e-mail (code) dans le chat.")
    with tempfile.TemporaryDirectory() as tmp:
        theme_zip = write_theme_zip(Path(tmp) / "youpii-theme.zip")
        try:
            Provisioner(cfg, progress=progress).run(brief, site, str(theme_zip))
        finally:
            site.save(state_path)  # pour reprendre là où on s'est arrêté

    progress("J'attends que votre site réponde sur Internet...")
    wait_online(site.url)
    progress("Je publie vos pages...")
    client = wordpress.WordPressClient(site.url, site.wp_admin_user, site.wp_app_password)
    result = client.publish(plan, media_dir=st.dir / "medias")
    for page_id, _ in client.other_published_pages(set(result.pages.values())):  # page d'exemple de WordPress
        client.unpublish_page(page_id)
    progress("Je vide le cache pour que la nouvelle version s'affiche...")
    try:
        purge_site(site, cfg)
    except ProvisionError as err:  # le site est publié ; il s'affichera à l'expiration du cache
        log.warning("cache Cloudflare non vidé pour %s : %s", site_id, err)
    return OnlineResult(site.url, number, site.wp_admin_user, site.wp_admin_password, state_path,
                        site.ispc_username)
