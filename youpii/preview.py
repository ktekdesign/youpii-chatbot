"""Aperçu HTML d'un plan, identique au site WordPress publié (même CSS que le thème).

Sert à la ligne de commande (fichiers locaux) et à l'interface web (pages servies).
"""

from __future__ import annotations

from datetime import date
from html import escape
from pathlib import Path
from typing import Callable

from .plan import SitePlan, is_remote, iter_images
from .render import fonts_for, render_footer, render_header, render_site, site_whatsapp, soft_background, style_css

THEME_DIR = Path(__file__).resolve().parent / "wordpress_theme" / "youpii"

# Reproduit, pour l'aperçu local, ce que WordPress fournit autour du thème Youpii
# (variables de palette, largeur du contenu, colonnes). Tout le style Youpii vient
# de assets/youpii.css, le même fichier que sur le site publié.
PREVIEW_BASE_CSS = """
:root{--wp--preset--color--youpii-principal:%(main)s;--wp--preset--color--youpii-secondaire:%(second)s;
  --wp--preset--color--youpii-doux:%(soft)s;--wp--preset--color--youpii-sombre:%(dark)s;--wp--preset--color--youpii-clair:#fff;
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
.has-youpii-sombre-background-color{background-color:%(dark)s}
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



def sample_posts(lang: str) -> Callable[[str], str]:
    """Les listes d'articles sont calculées par WordPress : l'aperçu montre 3 cartes
    d'exemple et la pagination, pour que le client voie la mise en page."""
    import re

    from .langues import site_text

    title, text = escape(site_text(lang, "exemple_article")), escape(site_text(lang, "exemple_extrait"))
    more = escape(site_text(lang, "lire_suite"))
    card = (
        '<li><div class="wp-block-group yp-post"><figure class="wp-block-post-featured-image yp-post-img">'
        '<div style="aspect-ratio:16/10;background:linear-gradient(135deg,var(--yp-soft),color-mix(in srgb,var(--yp-main) 25%,#fff))">'
        '</div></figure><div class="wp-block-group yp-post-body">'
        f'<h3 class="wp-block-post-title yp-post-title"><a href="#">{title}</a></h3>'
        f'<div class="wp-block-post-excerpt yp-post-excerpt"><p class="wp-block-post-excerpt__excerpt">{text}</p>'
        f'<p class="wp-block-post-excerpt__more-text"><a class="wp-block-post-excerpt__more-link" href="#">{more}</a></p>'
        "</div></div></div></li>"
    )
    posts = f'<ul class="wp-block-post-template yp-posts-grid">{card * 3}</ul>'
    pages = ('<nav class="wp-block-query-pagination yp-pagination" style="display:flex;justify-content:center">'
             '<span class="page-numbers current">1</span><a class="page-numbers" href="#">2</a>'
             f'<a class="page-numbers" href="#">{escape(site_text(lang, "suivant"))} →</a></nav>')

    def apply(html: str) -> str:
        html = re.sub(r"<!-- wp:post-template .*?<!-- /wp:post-template -->", lambda m: posts, html, flags=re.S)
        html = re.sub(r"<!-- wp:query-pagination .*?<!-- /wp:query-pagination -->", lambda m: pages, html, flags=re.S)
        return re.sub(r"<!-- wp:query-no-results -->.*?<!-- /wp:query-no-results -->", "", html, flags=re.S)

    return apply


def preview_pages(
    plan: SitePlan,
    page_href: Callable[[str], str] = lambda slug: f"{slug}.html",
    image_url: Callable[[str], str] | None = None,
) -> dict[str, str]:
    """Renvoie {slug: page HTML complète}. `page_href` donne le lien d'une page,
    `image_url` transforme le chemin local d'une photo en adresse pour le navigateur."""
    plan = plan.model_copy(deep=True)
    image_url = image_url or (lambda path: Path(path).resolve().as_uri())
    for img in iter_images(plan):
        if img.url and not is_remote(img.url) and not img.url.startswith("file:"):
            img.url = image_url(img.url)
    fonts = fonts_for(plan.style)
    css = PREVIEW_BASE_CSS % {
        "font": fonts["texte"],
        "font_titles": fonts["titres"],
        "dark": plan.style.couleur_fonce,
        "main": plan.style.couleur_principale,
        "second": plan.style.couleur_secondaire,
        "soft": soft_background(plan.style.couleur_principale),
    } + (THEME_DIR / "assets" / "youpii.css").read_text(encoding="utf-8") + style_css(plan)
    fonts_link = f"https://fonts.googleapis.com/css2?{fonts['google']}&display=swap"

    whatsapp = site_whatsapp(plan)
    wa_button = ""
    if whatsapp:
        php = (THEME_DIR / "functions.php").read_text(encoding="utf-8")
        icon = php.split("return '<svg", 1)[1].split("';", 1)[0]
        wa_button = f'<a class="yp-wa" href="https://wa.me/{whatsapp}" target="_blank" aria-label="WhatsApp"><svg{icon}</a>'

    def localize(html: str, current: str) -> str:
        # Les liens internes pointent vers /slug/ : on les adapte à l'aperçu.
        for page in plan.pages:
            target = f'href="{page_href(page.slug)}"'
            if page.slug == current:
                target += " aria-current=page"
            html = html.replace(f'href="/{page.slug}/"', target)
        accueil = f'href="{page_href("accueil")}"' + (" aria-current=page" if current == "accueil" else "")
        return html.replace('href="/"', accueil)

    header = render_header(plan, wp=False)
    sample = sample_posts(plan.langue)
    footer = render_footer(plan, date.today().year)
    pages = {}
    for slug, content in render_site(plan).items():
        content = sample(content)
        content = content.replace(
            'action="/?rest_route=/youpii/v1/contact"', 'action="#yp-envoye" onsubmit="location.hash=\'yp-envoye\';return false"'
        )
        pages[slug] = (
            f"<!doctype html><html lang='{plan.langue}'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(plan.nom)}</title>"
            f"<link rel='preconnect' href='https://fonts.gstatic.com' crossorigin>"
            f"<link rel='stylesheet' href='{fonts_link}'><style>{css}</style></head>"
            f"<body>{localize(header, slug)}<main class='yp-main'>{localize(content, slug)}</main>"
            f"{localize(footer, slug)}{wa_button}</body></html>"
        )
    return pages
