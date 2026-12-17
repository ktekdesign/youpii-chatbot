"""Ligne de commande pour tester Youpii de bout en bout, sans interface web.

    youpii entretien --sortie brief.json
    youpii generer brief.json --site boutique-ama
    youpii modifier boutique-ama "Mets la couleur verte de mon logo"
    youpii retour boutique-ama
    youpii images boutique-ama
    youpii apercu boutique-ama
    youpii extension
    youpii publier boutique-ama --url https://exemple.bj --utilisateur admin
"""

from __future__ import annotations

import argparse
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


def cmd_entretien(args) -> None:
    from .ai import Interview

    interview = Interview()
    turn = interview.send("Bonjour, je veux créer mon site.")
    while True:
        print(f"\nYoupii : {turn.reply}")
        if turn.brief:
            Path(args.sortie).write_text(turn.brief.model_dump_json(indent=2), encoding="utf-8")
            print(f"\nBrief enregistré dans {args.sortie}")
            return
        try:
            text = input("\nVous : ").strip()
        except EOFError:
            return
        if text:
            turn = interview.send(text)


def cmd_generer(args) -> None:
    from .ai import generate_plan

    from .images import fill_stock_images, provider_name

    brief = Brief.model_validate_json(Path(args.brief).read_text(encoding="utf-8"))
    plan = generate_plan(brief)
    store = _store(args.site)
    found = fill_stock_images(plan, store.dir / "medias")
    if not provider_name():
        print("Attention : aucune clé PIXABAY_API_KEY, le site sera sans photos (voir README).")
    elif found:
        print(f"{found} photos ajoutées depuis {provider_name()}.")
    number = store.save(plan)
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


PLUGIN_DIR = Path(__file__).resolve().parent / "wordpress_plugin" / "youpii-passerelle"

# Reproduit, pour l'aperçu local, ce que WordPress et un thème de blocs fournissent
# (palette, espacements, colonnes). Le style Youpii lui-même vient de youpii.css.
PREVIEW_BASE_CSS = """
:root{--wp--preset--color--youpii-principal:%(main)s;--wp--preset--color--youpii-secondaire:%(second)s;
  --wp--preset--color--youpii-doux:%(soft)s;--wp--preset--color--youpii-sombre:#101828;
  --wp--preset--spacing--40:clamp(1.5rem,3vw,2.2rem);--wp--preset--spacing--70:clamp(3.5rem,8vw,6rem);
  --wp--preset--spacing--80:clamp(4rem,10vw,7.5rem)}
*{box-sizing:border-box}
body{margin:0;font-family:%(font)s;color:#344054;line-height:1.65;font-size:17px;-webkit-font-smoothing:antialiased}
h1,h2,h3{font-family:%(font_titles)s;color:#101828}
h1{font-size:clamp(2.4rem,5.5vw,3.8rem);font-weight:800;line-height:1.08;letter-spacing:-.02em;margin:0 0 .5em}
h2{font-size:clamp(1.8rem,3.6vw,2.6rem);font-weight:800;line-height:1.15;letter-spacing:-.01em;margin:0 0 .6em}
h3{font-size:1.25rem;font-weight:700;margin:0 0 .5em}
a{color:%(main)s}
.wp-block-group.alignfull{padding-left:24px;padding-right:24px}
.wp-block-group.alignfull>*{max-width:1160px;margin-left:auto;margin-right:auto}
.wp-block-group>*:last-child{margin-bottom:0}
.wp-block-columns{display:flex;flex-wrap:wrap;gap:32px;margin:0 auto 24px}
.wp-block-column{flex:1 1 100%%;min-width:0}
@media (min-width:782px){.wp-block-columns{flex-wrap:nowrap}.wp-block-column{flex:1 1 0}}
.are-vertically-aligned-center{align-items:center}
.has-text-align-center{text-align:center}
.wp-block-buttons{display:flex;flex-wrap:wrap}
.wp-block-buttons.is-content-justification-center,.has-text-align-center~.wp-block-buttons,.yp-cards>.wp-block-buttons{justify-content:center}
.wp-block-button__link{display:inline-block;border-radius:999px;text-decoration:none;font-weight:700;
  background:%(second)s;color:#101828}
.has-youpii-principal-background-color{background-color:%(main)s}
.has-youpii-secondaire-background-color{background-color:%(second)s}
.has-youpii-doux-background-color{background-color:%(soft)s}
.has-youpii-clair-background-color{background-color:#fff}
.has-youpii-clair-color{color:#fff}.has-youpii-sombre-color{color:#101828}
img{max-width:100%%;height:auto;display:block}
.wp-block-image{margin:0}
.wp-block-list{padding-left:1.2em}
.wp-block-gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}
.wp-block-gallery img{aspect-ratio:4/3;object-fit:cover;border-radius:16px;width:100%%}
.yp-header{position:sticky;top:0;z-index:50;background:rgba(255,255,255,.92);backdrop-filter:blur(10px);
  border-bottom:1px solid rgba(16,24,40,.06)}
.yp-header-in{max-width:1160px;margin:0 auto;padding:14px 24px;display:flex;align-items:center;gap:28px}
.yp-logo{font-family:%(font_titles)s;font-weight:800;font-size:1.25rem;color:#101828;text-decoration:none;margin-right:auto}
.yp-logo span{color:%(main)s}
.yp-nav{display:flex;gap:22px;overflow-x:auto}
.yp-nav a{color:#344054;text-decoration:none;font-weight:600;font-size:.95rem;white-space:nowrap}
.yp-nav a:hover,.yp-nav a.on{color:%(main)s}
.yp-header .wp-block-button__link{background:%(main)s;color:#fff;padding:.7em 1.4em;font-size:.95rem;white-space:nowrap}
.yp-footer{background:#101828;color:#98A2B3;padding:64px 24px 28px;font-size:.95rem}
.yp-footer-in{max-width:1160px;margin:0 auto;display:grid;grid-template-columns:2fr 1fr 1.4fr;gap:40px}
.yp-footer strong{display:block;color:#fff;font-family:%(font_titles)s;font-size:1.2rem;margin-bottom:.6rem}
.yp-footer h4{color:#fff;margin:0 0 .8rem;font-size:1rem}
.yp-footer a{color:#D0D5DD;text-decoration:none;display:block;padding:.2rem 0}
.yp-footer-bas{max-width:1160px;margin:40px auto 0;padding-top:20px;border-top:1px solid #344054;font-size:.85rem}
@media (max-width:860px){.yp-nav{display:none}.yp-footer-in{grid-template-columns:1fr}}
"""


def _contact_section(plan):
    from .plan import Contact

    for page in plan.pages:
        for section in page.sections:
            if isinstance(section, Contact):
                return page.slug, section
    return None, None


def cmd_apercu(args) -> None:
    from .plan import Bouton, is_remote, iter_images
    from .render import FONTS, GOOGLE_FONTS, button_href, render_site, site_whatsapp, tint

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
        "soft": tint(plan.style.couleur_principale, 0.93),
    } + (PLUGIN_DIR / "youpii.css").read_text(encoding="utf-8")
    fonts_link = f"https://fonts.googleapis.com/css2?{GOOGLE_FONTS[plan.style.ambiance]}&display=swap"

    whatsapp = site_whatsapp(plan)
    contact_slug, contact = _contact_section(plan)
    if whatsapp:
        cta = Bouton(libelle="Nous écrire", cible="whatsapp", valeur=whatsapp)
    elif contact_slug:
        cta = Bouton(libelle="Nous contacter", cible="page", valeur=contact_slug)
    else:
        cta = None
    pages_links = "".join(f'<a href="{p.slug}.html">{escape(p.titre)}</a>' for p in plan.pages)
    contact_lines = ""
    if contact:
        for value in (contact.telephone, contact.email, contact.adresse):
            if value:
                contact_lines += f"<a>{escape(value)}</a>"
    footer = (
        f'<footer class="yp-footer"><div class="yp-footer-in"><div><strong>{escape(plan.nom)}</strong>'
        f"<p>{escape(plan.slogan)}</p></div><div><h4>Pages</h4>{pages_links}</div>"
        f"<div><h4>Contact</h4>{contact_lines}</div></div>"
        f'<div class="yp-footer-bas">© {escape(plan.nom)}. Site créé avec Youpii.</div></footer>'
    )
    wa_button = ""
    if whatsapp:
        icon = (PLUGIN_DIR / "youpii-passerelle.php").read_text(encoding="utf-8").split("return '", 1)[1].split("';", 1)[0]
        wa_button = f'<a class="yp-wa" href="https://wa.me/{whatsapp}" target="_blank" aria-label="WhatsApp">{icon}</a>'

    def local(href: str) -> str:
        return href[1:-1] + ".html" if href.startswith("/") else href

    for slug, content in render_site(plan).items():
        # Les liens internes pointent vers /slug/ : on les adapte au dossier local.
        for page in plan.pages:
            content = content.replace(f'href="/{page.slug}/"', f'href="{page.slug}.html"')
        content = content.replace('action="/?rest_route=/youpii/v1/contact"', 'action="#yp-envoye" onsubmit="location.hash=\'yp-envoye\';return false"')
        nav = "".join(
            f'<a href="{p.slug}.html"{" class=on" if p.slug == slug else ""}>{escape(p.titre)}</a>' for p in plan.pages
        )
        cta_html = (
            f'<a class="wp-block-button__link" href="{escape(local(button_href(cta)))}">{escape(cta.libelle)}</a>' if cta else ""
        )
        html = (
            f"<!doctype html><html lang='{plan.langue}'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(plan.nom)}</title>"
            f"<link rel='preconnect' href='https://fonts.gstatic.com' crossorigin>"
            f"<link rel='stylesheet' href='{fonts_link}'><style>{css}</style></head>"
            f'<body><header class="yp-header"><div class="yp-header-in">'
            f'<a class="yp-logo" href="accueil.html">{escape(plan.nom)}<span>.</span></a>'
            f'<nav class="yp-nav">{nav}</nav>{cta_html}</div></header>'
            f"<main>{content}</main>{footer}{wa_button}</body></html>"
        )
        (out / f"{slug}.html").write_text(html, encoding="utf-8")
    print(f"Aperçu de la version {number} : {out / 'accueil.html'}")


def cmd_extension(args) -> None:
    """Écrit le zip de l'extension WordPress, à installer via Extensions > Ajouter > Téléverser."""
    import zipfile

    target = Path(args.sortie)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(PLUGIN_DIR.iterdir()):
            if file.is_file():
                zf.write(file, f"youpii-passerelle/{file.name}")
    print(f"Extension écrite : {target}. Installez-la dans WordPress : Extensions > Ajouter > Téléverser.")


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
    if not result.extension_active:
        print("Attention : l'extension Youpii Passerelle n'est pas active sur ce site. Sans elle, pas de "
              "formulaire de contact ni de mise en forme. Créez-la avec « youpii extension » et installez-la.")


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

    p = sub.add_parser("extension", help="Écrire le zip de l'extension WordPress Youpii Passerelle")
    p.add_argument("--sortie", default="youpii-passerelle.zip")
    p.set_defaults(func=cmd_extension)

    p = sub.add_parser("publier", help="Publier la dernière version sur WordPress")
    p.add_argument("site")
    p.add_argument("--url", required=True)
    p.add_argument("--utilisateur", required=True)
    p.add_argument("--retirer-anciennes", action="store_true",
                   help="Passer en brouillon les pages publiées qui ne sont plus dans le plan")
    p.set_defaults(func=cmd_publier)

    args = parser.parse_args(argv)
    from .ai import YoupiiError
    from .wordpress import WordPressError

    try:
        args.func(args)
    except (YoupiiError, WordPressError, ValueError, FileNotFoundError) as err:
        sys.exit(f"Erreur : {err}")


if __name__ == "__main__":
    main()
