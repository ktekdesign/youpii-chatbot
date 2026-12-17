"""Ligne de commande pour tester Youpii de bout en bout, sans interface web.

    youpii entretien --sortie brief.json
    youpii generer brief.json --site boutique-ama
    youpii modifier boutique-ama "Mets la couleur verte de mon logo"
    youpii retour boutique-ama
    youpii images boutique-ama
    youpii apercu boutique-ama
    youpii theme
    youpii publier boutique-ama --url https://exemple.bj --utilisateur admin
    youpii mettre-en-ligne boutique-ama      (ISPConfig + Cloudflare + WordPress, puis publication)
    youpii creer-site --site boutique-ama    (tout d'un coup : entretien, génération, mise en ligne)
"""

from __future__ import annotations

import argparse

import httpx
import logging
import os
import sys
from html import escape
from pathlib import Path

from . import config
from .plan import Brief


def _store(site: str):
    from .versions import VersionStore

    return VersionStore(config.VERSIONS_DIR, site)


def _latest(site: str):
    latest = _store(site).latest()
    if not latest:
        sys.exit(f"Aucune version pour « {site} ». Lancez d'abord : youpii generer brief.json --site {site}")
    return latest


def _print_missing(plan) -> None:
    if plan.a_completer:
        print("\nÀ compléter par le client :")
        for item in plan.a_completer:
            print(f"  - {item}")


def cmd_entretien(args) -> bool:
    from .ai import Interview

    interview = Interview()
    turn = interview.send("Bonjour, je veux créer mon site.")
    while True:
        print(f"\nYoupii : {turn.reply}")
        if turn.brief:
            Path(args.sortie).write_text(turn.brief.model_dump_json(indent=2), encoding="utf-8")
            print(f"\nBrief enregistré dans {args.sortie}")
            return True
        text = ""
        while not text:  # une ligne vide ne relance pas la question
            try:
                text = input("\nVous : ").strip()
            except EOFError:
                return False
        turn = interview.send(text)


def cmd_generer(args) -> None:
    from .ai import generate_plan

    from .images import fill_stock_images, provider_name

    from .ai import analyze_reference

    brief = Brief.model_validate_json(Path(args.brief).read_text(encoding="utf-8"))
    notes = ""
    if brief.site_reference.strip():
        print(f"Analyse du style de {brief.site_reference.strip()}...")
        notes = analyze_reference(brief.site_reference.strip())
        print("Style du site de référence :\n" + notes if notes else "Site de référence inaccessible : style par défaut.")
    plan = generate_plan(brief, notes=notes)
    store = _store(args.site)
    found = fill_stock_images(plan, store.dir / "medias")
    if not provider_name():
        print("Attention : aucune clé PIXABAY_API_KEY, le site sera sans photos (voir README).")
    elif found:
        print(f"{found} photos ajoutées depuis {provider_name()}.")
    number = store.save(plan)
    (store.dir / "brief.json").write_text(brief.model_dump_json(indent=2), encoding="utf-8")
    print(f"Version {number} créée : {len(plan.pages)} pages ({', '.join(p.titre for p in plan.pages)})")
    _print_missing(plan)


def cmd_modifier(args) -> None:
    from .ai import edit_plan

    _, plan = _latest(args.site)
    new_plan = edit_plan(plan, args.demande)
    number = _store(args.site).save(new_plan)
    print(f"Version {number} créée.")
    _print_missing(new_plan)


def cmd_retour(args) -> None:
    number, _ = _store(args.site).rollback()
    print(f"Version précédente restaurée (enregistrée comme version {number}).")


def cmd_images(args) -> None:
    from .images import fill_stock_images

    _, plan = _latest(args.site)
    store = _store(args.site)
    found = fill_stock_images(plan, store.dir / "medias")
    if not found:
        print("Aucune image ajoutée (clé PIXABAY_API_KEY absente, ou rien à chercher).")
        return
    number = store.save(plan)
    print(f"{found} images ajoutées. Version {number} créée.")


THEME_DIR = Path(__file__).resolve().parent / "wordpress_theme" / "youpii"

# Reproduit, pour l'aperçu local, ce que WordPress fournit autour du thème Youpii
# (variables de palette, largeur du contenu, colonnes). Tout le style Youpii vient
# de assets/youpii.css, le même fichier que sur le site publié.
PREVIEW_BASE_CSS = """
:root{--wp--preset--color--youpii-principal:%(main)s;--wp--preset--color--youpii-secondaire:%(second)s;
  --wp--preset--color--youpii-doux:%(soft)s;--wp--preset--color--youpii-sombre:#0B0F19;--wp--preset--color--youpii-clair:#fff;
  --wp--preset--spacing--40:clamp(1.5rem,3vw,2.2rem);--wp--preset--spacing--60:clamp(2.5rem,6vw,4rem);
  --wp--preset--spacing--70:clamp(3.5rem,8vw,6rem);--wp--preset--spacing--80:clamp(4rem,10vw,7.5rem)}
*{box-sizing:border-box}
body{margin:0;font-family:%(font)s;color:#3A4252;line-height:1.65;font-size:17px}
h1,h2,h3,h4{font-family:%(font_titles)s;margin:0 0 .6em}
h1{font-size:clamp(2.4rem,5.5vw,3.8rem);font-weight:800;line-height:1.08;letter-spacing:-.02em}
h2{font-size:clamp(1.8rem,3.6vw,2.6rem);font-weight:800;line-height:1.15;letter-spacing:-.01em}
h3{font-size:1.25rem;font-weight:700}
p{margin:0 0 1.1em}
a{color:%(main)s}
.alignfull{padding-left:24px;padding-right:24px}
.alignfull:not(.wp-block-cover)>*:not(.alignfull){max-width:1160px;margin-left:auto;margin-right:auto}
.wp-block-group>*:last-child{margin-bottom:0}
.wp-block-columns{display:flex;flex-wrap:wrap;gap:32px;margin:0 auto 24px}
.wp-block-column{flex:1 1 100%%;min-width:0}
@media (min-width:782px){.wp-block-columns{flex-wrap:nowrap}.wp-block-column{flex:1 1 0}}
.are-vertically-aligned-center{align-items:center}
.has-text-align-center{text-align:center}
.wp-block-buttons{display:flex;flex-wrap:wrap}
.has-text-align-center~.wp-block-buttons,.yp-cards>.wp-block-buttons{justify-content:center}
.wp-block-button__link{display:inline-block;text-decoration:none;background:%(second)s;color:#0B0F19}
.has-youpii-principal-background-color{background-color:%(main)s}
.has-youpii-secondaire-background-color{background-color:%(second)s}
.has-youpii-doux-background-color{background-color:%(soft)s}
.has-youpii-sombre-background-color{background-color:#0B0F19}
.has-youpii-clair-background-color{background-color:#fff}
.has-youpii-clair-color{color:#fff}
img{max-width:100%%;height:auto;display:block}
.wp-block-image{margin:0}
.wp-block-list{padding-left:1.2em}
.wp-block-cover{position:relative;display:flex;align-items:center;padding:6rem 24px;color:#fff}
.wp-block-cover__image-background{position:absolute;inset:0;width:100%%;height:100%%;object-fit:cover;z-index:-2}
.wp-block-cover__background{position:absolute;inset:0;z-index:-1}
.wp-block-cover__inner-container{position:relative;width:100%%}
.wp-block-gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}
.wp-block-gallery img{aspect-ratio:4/3;object-fit:cover;border-radius:16px;width:100%%}
"""


def cmd_apercu(args) -> None:
    from datetime import date

    from .plan import is_remote, iter_images
    from .render import FONTS, GOOGLE_FONTS, render_footer, render_header, render_site, site_whatsapp, soft_background, style_css

    number, plan = _latest(args.site)
    for img in iter_images(plan):  # photos locales : chemin utilisable par le navigateur
        if img.url and not is_remote(img.url) and not img.url.startswith("file:"):
            img.url = Path(img.url).resolve().as_uri()
    out = Path(args.dossier) / args.site
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.html"):  # pages d'une version précédente qui n'existent plus
        old.unlink()
    fonts = FONTS[plan.style.ambiance]
    css = PREVIEW_BASE_CSS % {
        "font": fonts["texte"],
        "font_titles": fonts["titres"],
        "main": plan.style.couleur_principale,
        "second": plan.style.couleur_secondaire,
        "soft": soft_background(plan.style.couleur_principale),
    } + (THEME_DIR / "assets" / "youpii.css").read_text(encoding="utf-8") + style_css(plan)
    fonts_link = f"https://fonts.googleapis.com/css2?{GOOGLE_FONTS[plan.style.ambiance]}&display=swap"

    whatsapp = site_whatsapp(plan)
    wa_button = ""
    if whatsapp:
        php = (THEME_DIR / "functions.php").read_text(encoding="utf-8")
        icon = php.split("return '<svg", 1)[1].split("';", 1)[0]
        wa_button = f'<a class="yp-wa" href="https://wa.me/{whatsapp}" target="_blank" aria-label="WhatsApp"><svg{icon}</a>'

    def localize(html: str, current: str) -> str:
        # Les liens internes pointent vers /slug/ : on les adapte au dossier local.
        for page in plan.pages:
            target = f'href="{page.slug}.html"'
            if page.slug == current:
                target += " aria-current=page"
            html = html.replace(f'href="/{page.slug}/"', target)
        accueil = 'href="accueil.html"' + (" aria-current=page" if current == "accueil" else "")
        return html.replace('href="/"', accueil)

    header = render_header(plan)
    footer = render_footer(plan, date.today().year)
    for slug, content in render_site(plan).items():
        content = content.replace(
            'action="/?rest_route=/youpii/v1/contact"', 'action="#yp-envoye" onsubmit="location.hash=\'yp-envoye\';return false"'
        )
        html = (
            f"<!doctype html><html lang='{plan.langue}'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(plan.nom)}</title>"
            f"<link rel='preconnect' href='https://fonts.gstatic.com' crossorigin>"
            f"<link rel='stylesheet' href='{fonts_link}'><style>{css}</style></head>"
            f"<body>{localize(header, slug)}<main class='yp-main'>{localize(content, slug)}</main>"
            f"{localize(footer, slug)}{wa_button}</body></html>"
        )
        (out / f"{slug}.html").write_text(html, encoding="utf-8")
    print(f"Aperçu de la version {number} : {out / 'accueil.html'}")


def write_theme_zip(target: Path) -> Path:
    import zipfile

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(THEME_DIR.rglob("*")):
            if file.is_file():
                zf.write(file, f"youpii/{file.relative_to(THEME_DIR).as_posix()}")
    return target


def cmd_theme(args) -> None:
    """Écrit le zip du thème, à installer via Apparence > Thèmes > Ajouter > Téléverser."""
    target = Path(args.sortie)
    write_theme_zip(target)
    print(
        f"Thème écrit : {target}. Installez-le dans WordPress : Apparence > Thèmes > Ajouter > "
        "Téléverser un thème, puis activez-le."
    )


def cmd_publier(args) -> None:
    from .wordpress import WordPressClient

    password = os.environ.get("WP_APP_PASSWORD")
    if not password:
        sys.exit("Définissez WP_APP_PASSWORD (mot de passe d'application WordPress).")
    number, plan = _latest(args.site)
    client = WordPressClient(args.url, args.utilisateur, password)
    result = client.publish(plan)
    print(f"Version {number} publiée : {len(result.pages)} pages sur {args.url}")
    others = client.other_published_pages(set(result.pages.values()))
    if others and args.retirer_anciennes:
        for page_id, slug in others:
            client.unpublish_page(page_id)
        print("Pages retirées du site (passées en brouillon, récupérables) : " + ", ".join(s for _, s in others))
    elif others:
        print("Ces pages publiées ne font pas partie du site généré : " + ", ".join(s for _, s in others))
        print("Pour les retirer (en brouillon), relancez avec --retirer-anciennes.")
    if not result.theme_active:
        print("Attention : le thème Youpii n'est pas actif sur ce site. Sans lui, pas d'en-tête, de pied de page, "
              "de formulaire ni de mise en forme Youpii. Créez-le avec « youpii theme », installez-le et activez-le "
              "(Apparence > Thèmes > Ajouter > Téléverser), puis publiez à nouveau.")


def _wait_online(url: str, attempts: int = 30, delay: float = 10) -> None:
    """Attend que le nouveau site réponde (DNS Cloudflare et tâches ISPConfig)."""
    import time

    for i in range(attempts):
        try:
            r = httpx.get(url.rstrip("/") + "/wp-json/", timeout=20, follow_redirects=True)
            if r.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        if i < attempts - 1:
            time.sleep(delay)
    raise ValueError(f"le site {url} ne répond pas encore. Relancez la même commande dans quelques minutes.")


def cmd_mettre_en_ligne(args) -> None:
    import tempfile

    from .provision import OnlineSite, ProvisionConfig, Provisioner, new_site, slugify
    from .wordpress import WordPressClient

    store = _store(args.site)
    brief_path = Path(args.brief) if args.brief else store.dir / "brief.json"
    if not brief_path.exists():
        sys.exit(f"Brief introuvable ({brief_path}). Indiquez-le avec --brief brief.json.")
    brief = Brief.model_validate_json(brief_path.read_text(encoding="utf-8"))
    number, plan = _latest(args.site)
    cfg = ProvisionConfig.from_env()

    state_path = store.dir / "en_ligne.json"
    site = OnlineSite.load(state_path) or new_site(slugify(args.sous_domaine or args.site), cfg.domaine)
    print(f"Mise en ligne de « {brief.nom} » sur {site.url}")
    with tempfile.TemporaryDirectory() as tmp:
        theme_zip = write_theme_zip(Path(tmp) / "youpii-theme.zip")
        try:
            Provisioner(cfg, progress=lambda m: print("  - " + m)).run(brief, site, str(theme_zip))
        finally:
            site.save(state_path)  # pour reprendre là où on s'est arrêté

    print("  - Attente de la réponse du site...")
    _wait_online(site.url)
    print(f"  - Publication de la version {number}...")
    client = WordPressClient(site.url, site.wp_admin_user, site.wp_app_password)
    result = client.publish(plan)
    others = client.other_published_pages(set(result.pages.values()))
    for page_id, _ in others:  # page d'exemple de WordPress
        client.unpublish_page(page_id)
    print(f"\nVotre site est en ligne : {site.url}")
    print(f"Administration : {site.url}/wp-admin/ (identifiant {site.wp_admin_user}, "
          f"mot de passe dans {state_path})")
    print("Attention : ce fichier contient les mots de passe du client. Ne le partagez pas.")
    _print_missing(plan)


def cmd_creer_site(args) -> None:
    """Le parcours complet du client : entretien, génération, mise en ligne, adresse du site."""
    brief_path = str(_store(args.site).dir / "brief.json")
    if not cmd_entretien(argparse.Namespace(sortie=brief_path)):
        sys.exit("Entretien interrompu : rien n'a été créé.")
    print("\nYoupii prépare votre site, cela prend quelques minutes...")
    cmd_generer(argparse.Namespace(brief=brief_path, site=args.site))
    cmd_mettre_en_ligne(argparse.Namespace(site=args.site, brief=brief_path, sous_domaine=args.sous_domaine))


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=os.environ.get("YOUPII_LOG", "WARNING"))
    parser = argparse.ArgumentParser(prog="youpii", description="Prototype Youpii")
    sub = parser.add_subparsers(required=True)

    p = sub.add_parser("entretien", help="Mener l'entretien guidé dans le terminal")
    p.add_argument("--sortie", default="brief.json")
    p.set_defaults(func=cmd_entretien)

    p = sub.add_parser("generer", help="Générer le plan du site à partir d'un brief")
    p.add_argument("brief")
    p.add_argument("--site", required=True, help="Identifiant du site, ex. boutique-ama")
    p.set_defaults(func=cmd_generer)

    p = sub.add_parser("modifier", help="Appliquer une demande de correction")
    p.add_argument("site")
    p.add_argument("demande")
    p.set_defaults(func=cmd_modifier)

    p = sub.add_parser("retour", help="Revenir à la version précédente")
    p.add_argument("site")
    p.set_defaults(func=cmd_retour)

    p = sub.add_parser("images", help="Compléter les images (Pixabay ou Pexels)")
    p.add_argument("site")
    p.set_defaults(func=cmd_images)

    p = sub.add_parser("apercu", help="Écrire un aperçu HTML local")
    p.add_argument("site")
    p.add_argument("--dossier", default="apercu")
    p.set_defaults(func=cmd_apercu)

    p = sub.add_parser("theme", aliases=["extension"], help="Écrire le zip du thème WordPress Youpii")
    p.add_argument("--sortie", default="youpii-theme.zip")
    p.set_defaults(func=cmd_theme)

    p = sub.add_parser("publier", help="Publier la dernière version sur WordPress")
    p.add_argument("site")
    p.add_argument("--url", required=True)
    p.add_argument("--utilisateur", required=True)
    p.add_argument("--retirer-anciennes", action="store_true",
                   help="Passer en brouillon les pages publiées qui ne sont plus dans le plan")
    p.set_defaults(func=cmd_publier)

    p = sub.add_parser("mettre-en-ligne", help="Créer client, site, base et WordPress sur le VPS, puis publier")
    p.add_argument("site")
    p.add_argument("--brief", help="Brief à utiliser (par défaut celui enregistré par « generer »)")
    p.add_argument("--sous-domaine", help="Sous-domaine voulu (par défaut l'identifiant du site)")
    p.set_defaults(func=cmd_mettre_en_ligne)

    p = sub.add_parser("creer-site", help="Parcours complet : entretien, génération, mise en ligne")
    p.add_argument("--site", required=True, help="Identifiant du site, ex. boutique-ama")
    p.add_argument("--sous-domaine")
    p.set_defaults(func=cmd_creer_site)

    args = parser.parse_args(argv)
    from .ai import YoupiiError
    from .provision import ProvisionError
    from .wordpress import WordPressError

    try:
        args.func(args)
    except (YoupiiError, WordPressError, ProvisionError, ValueError, FileNotFoundError) as err:
        sys.exit(f"Erreur : {err}")
    except httpx.HTTPError as err:
        sys.exit(f"Erreur : impossible de joindre le site ({err}). Vérifiez l'adresse et que le site est démarré.")


if __name__ == "__main__":
    main()
