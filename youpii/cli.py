"""Ligne de commande pour tester Youpii de bout en bout, sans interface web.

    youpii entretien --sortie brief.json
    youpii generer brief.json --site boutique-ama
    youpii modifier boutique-ama "Mets la couleur verte de mon logo"
    youpii retour boutique-ama
    youpii images boutique-ama
    youpii apercu boutique-ama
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

    brief = Brief.model_validate_json(Path(args.brief).read_text(encoding="utf-8"))
    plan = generate_plan(brief)
    number = _store(args.site).save(plan)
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
    found = fill_stock_images(plan)
    if not found:
        print("Aucune image ajoutée (clé PEXELS_API_KEY absente, ou rien à chercher).")
        return
    number = _store(args.site).save(plan)
    print(f"{found} images ajoutées. Version {number} créée.")


PREVIEW_CSS = """
body{margin:0;font-family:%(font)s;color:#1A1A1A;line-height:1.5}
.wp-block-group{padding:48px 24px}.wp-block-group>*{max-width:960px;margin-left:auto;margin-right:auto}
.wp-block-columns{display:flex;flex-wrap:wrap;gap:32px}.wp-block-column{flex:1 1 240px}
.are-vertically-aligned-center{align-items:center}
.has-text-align-center{text-align:center}.wp-block-buttons{display:flex;gap:12px}
.has-text-align-center~.wp-block-buttons{justify-content:center}
.wp-block-button__link{display:inline-block;padding:12px 24px;border-radius:6px;text-decoration:none;
  background:%(second)s;color:#1A1A1A;font-weight:600}
img{max-width:100%%;height:auto;border-radius:8px}
.has-youpii-principal-background-color{background:%(main)s}.has-youpii-secondaire-background-color{background:%(second)s}
.wp-block-button__link.has-youpii-principal-background-color{background:%(main)s;color:#fff}
.has-youpii-clair-color{color:#fff}.has-youpii-sombre-color{color:#1A1A1A}
.wp-block-gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px}
nav{padding:12px 24px;display:flex;flex-wrap:wrap;gap:8px 16px;border-bottom:1px solid #ddd}nav a{color:%(main)s}
"""


def cmd_apercu(args) -> None:
    from .render import FONTS, render_site

    number, plan = _latest(args.site)
    out = Path(args.dossier) / args.site
    out.mkdir(parents=True, exist_ok=True)
    css = PREVIEW_CSS % {
        "font": FONTS[plan.style.ambiance],
        "main": plan.style.couleur_principale,
        "second": plan.style.couleur_secondaire,
    }
    nav = "".join(f'<a href="{p.slug}.html">{escape(p.titre)}</a>' for p in plan.pages)
    for slug, content in render_site(plan).items():
        # Les liens internes des boutons pointent vers /slug/ : on les adapte au dossier local.
        for page in plan.pages:
            content = content.replace(f'href="/{page.slug}/"', f'href="{page.slug}.html"')
        html = (
            f"<!doctype html><html lang='{plan.langue}'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(plan.nom)}</title><style>{css}</style></head>"
            f"<body><nav><strong>{escape(plan.nom)}</strong>{nav}</nav>{content}</body></html>"
        )
        (out / f"{slug}.html").write_text(html, encoding="utf-8")
    print(f"Aperçu de la version {number} : {out / 'accueil.html'}")


def cmd_publier(args) -> None:
    from .wordpress import WordPressClient

    password = os.environ.get("WP_APP_PASSWORD")
    if not password:
        sys.exit("Définissez WP_APP_PASSWORD (mot de passe d'application WordPress).")
    number, plan = _latest(args.site)
    result = WordPressClient(args.url, args.utilisateur, password).publish(plan)
    print(f"Version {number} publiée : {len(result.pages)} pages sur {args.url}")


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

    p = sub.add_parser("images", help="Compléter les images depuis Pexels")
    p.add_argument("site")
    p.set_defaults(func=cmd_images)

    p = sub.add_parser("apercu", help="Écrire un aperçu HTML local")
    p.add_argument("site")
    p.add_argument("--dossier", default="apercu")
    p.set_defaults(func=cmd_apercu)

    p = sub.add_parser("publier", help="Publier la dernière version sur WordPress")
    p.add_argument("site")
    p.add_argument("--url", required=True)
    p.add_argument("--utilisateur", required=True)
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
