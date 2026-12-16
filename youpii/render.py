"""Transforme un SitePlan en contenu WordPress : blocs Gutenberg natifs et styles globaux.

Seuls des blocs du cœur de WordPress sont utilisés (group, columns, heading,
paragraph, image, buttons, list, details, quote, gallery, latest-posts), avec le
balisage exact que l'éditeur attend, pour que le client puisse retoucher ses pages
sans message « bloc invalide ».
"""

from __future__ import annotations

import json
import re
from html import escape as _escape

from .plan import (
    Accroche,
    Actualites,
    AppelAction,
    APropos,
    Bouton,
    Chiffres,
    Contact,
    Don,
    Equipe,
    Faq,
    Galerie,
    Image,
    Page,
    Services,
    SitePlan,
    Temoignages,
)

# Couleurs ajoutées à la palette du thème. Les classes CSS correspondantes
# (has-youpii-principal-background-color, etc.) sont générées par WordPress.
PRINCIPAL = "youpii-principal"
SECONDAIRE = "youpii-secondaire"
CLAIR = "youpii-clair"
SOMBRE = "youpii-sombre"

FONTS = {
    "moderne": "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif",
    "classique": "Georgia, 'Times New Roman', serif",
    "chaleureux": "'Trebuchet MS', 'Gill Sans', system-ui, sans-serif",
}

SECTION_PADDING = {
    "spacing": {"padding": {"top": "var:preset|spacing|60", "bottom": "var:preset|spacing|60"}}
}


# --- Blocs élémentaires -------------------------------------------------------


def escape(text: str) -> str:
    """Échappe un texte affiché. Les apostrophes restent telles quelles, comme dans l'éditeur."""
    return _escape(text, quote=False)


def attr(text: str) -> str:
    """Échappe une valeur d'attribut HTML (entre guillemets doubles)."""
    return _escape(text, quote=False).replace('"', "&quot;")


def _attrs(attrs: dict | None) -> str:
    return " " + json.dumps(attrs, ensure_ascii=False, separators=(",", ":")) if attrs else ""


def _style_attr(style: dict | None) -> str:
    if not style:
        return ""
    padding = style.get("spacing", {}).get("padding", {})
    rules = []
    for side, value in padding.items():
        css = re.sub(r"^var:preset\|spacing\|(\w+)$", r"var(--wp--preset--spacing--\1)", value)
        rules.append(f"padding-{side}:{css}")
    return f' style="{";".join(rules)}"' if rules else ""


def heading(text: str, level: int = 2, center: bool = False) -> str:
    attrs: dict = {}
    classes = "wp-block-heading"
    if center:
        attrs["textAlign"] = "center"
        classes += " has-text-align-center"
    if level != 2:
        attrs["level"] = level
    return (
        f"<!-- wp:heading{_attrs(attrs)} -->\n"
        f'<h{level} class="{classes}">{escape(text)}</h{level}>\n'
        "<!-- /wp:heading -->"
    )


def paragraph(text: str, center: bool = False) -> str:
    if center:
        return (
            '<!-- wp:paragraph {"align":"center"} -->\n'
            f'<p class="has-text-align-center">{escape(text)}</p>\n'
            "<!-- /wp:paragraph -->"
        )
    return f"<!-- wp:paragraph -->\n<p>{escape(text)}</p>\n<!-- /wp:paragraph -->"


def image(img: Image) -> str:
    """Bloc image, ou chaîne vide si aucune image n'a pu être trouvée."""
    if not img.url:
        return ""
    return (
        '<!-- wp:image {"sizeSlug":"large"} -->\n'
        f'<figure class="wp-block-image size-large"><img src="{attr(img.url)}" alt="{attr(img.alt)}"/></figure>\n'
        "<!-- /wp:image -->"
    )


def button_href(bouton: Bouton) -> str:
    if bouton.cible == "whatsapp":
        return "https://wa.me/" + re.sub(r"\D", "", bouton.valeur)
    if bouton.cible == "telephone":
        return "tel:+" + re.sub(r"\D", "", bouton.valeur)
    if bouton.cible == "email":
        return "mailto:" + bouton.valeur.strip()
    return "/" + bouton.valeur.strip("/") + "/"


def buttons(bouton: Bouton, center: bool = False, on_secondary: bool = False) -> str:
    """Bouton. Sur un fond de couleur secondaire, il passe en couleur principale pour rester visible."""
    attrs = {"layout": {"type": "flex", "justifyContent": "center"}} if center else None
    button_attrs = {"backgroundColor": PRINCIPAL, "textColor": CLAIR} if on_secondary else None
    link_classes = "wp-block-button__link"
    if on_secondary:
        link_classes += f" has-{CLAIR}-color has-{PRINCIPAL}-background-color has-text-color has-background"
    return (
        f"<!-- wp:buttons{_attrs(attrs)} -->\n"
        f'<div class="wp-block-buttons"><!-- wp:button{_attrs(button_attrs)} -->\n'
        f'<div class="wp-block-button"><a class="{link_classes} wp-element-button" '
        f'href="{attr(button_href(bouton))}">{escape(bouton.libelle)}</a></div>\n'
        "<!-- /wp:button --></div>\n"
        "<!-- /wp:buttons -->"
    )


def bullet_list(items: list[str]) -> str:
    inner = "".join(
        f"<!-- wp:list-item -->\n<li>{escape(item)}</li>\n<!-- /wp:list-item -->" for item in items
    )
    return f'<!-- wp:list -->\n<ul class="wp-block-list">{inner}</ul>\n<!-- /wp:list -->'


def group(children: list[str], background: str | None = None, text: str | None = None) -> str:
    """Section pleine largeur, contenu centré, avec marges haute et basse."""
    attrs: dict = {"align": "full", "style": SECTION_PADDING}
    color_classes: list[str] = []
    if text:
        attrs["textColor"] = text
        color_classes.append(f"has-{text}-color")
    if background:
        attrs["backgroundColor"] = background
        color_classes.append(f"has-{background}-background-color")
    if text:
        color_classes.append("has-text-color")
    if background:
        color_classes.append("has-background")
    attrs["layout"] = {"type": "constrained"}
    classes = " ".join(["wp-block-group", "alignfull", *color_classes])
    body = "\n\n".join(c for c in children if c)
    return (
        f"<!-- wp:group{_attrs(attrs)} -->\n"
        f'<div class="{classes}"{_style_attr(SECTION_PADDING)}>{body}</div>\n'
        "<!-- /wp:group -->"
    )


def columns(cols: list[list[str]], center: bool = False) -> str:
    attrs = {"verticalAlignment": "center"} if center else None
    cls = "wp-block-columns are-vertically-aligned-center" if center else "wp-block-columns"
    col_attrs = {"verticalAlignment": "center"} if center else None
    col_cls = "wp-block-column is-vertically-aligned-center" if center else "wp-block-column"
    inner = "\n\n".join(
        f"<!-- wp:column{_attrs(col_attrs)} -->\n"
        f'<div class="{col_cls}">{chr(10).join(b for b in col if b)}</div>\n'
        "<!-- /wp:column -->"
        for col in cols
    )
    return f"<!-- wp:columns{_attrs(attrs)} -->\n<div class=\"{cls}\">{inner}</div>\n<!-- /wp:columns -->"


def _chunks(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


# --- Sections -----------------------------------------------------------------


def render_accroche(s: Accroche) -> str:
    texte = [heading(s.titre, level=1), paragraph(s.sous_titre), buttons(s.bouton)]
    img = image(s.image)
    body = columns([texte, [img]], center=True) if img else "\n\n".join(texte)
    return group([body], background=PRINCIPAL, text=CLAIR)


def render_a_propos(s: APropos) -> str:
    texte = [heading(s.titre), *[paragraph(p) for p in s.paragraphes]]
    img = image(s.image)
    if not img:
        return group(texte)
    cols = [texte, [img]] if s.image_a_droite else [[img], texte]
    return group([columns(cols, center=True)])


def render_services(s: Services) -> str:
    rows = [
        columns([[heading(e.titre, level=3), paragraph(e.description)] for e in row])
        for row in _chunks(s.elements, 3)
    ]
    intro = paragraph(s.introduction, center=True) if s.introduction else ""
    return group([heading(s.titre, center=True), intro, *rows])


def render_chiffres(s: Chiffres) -> str:
    rows = [
        columns([[heading(e.titre, level=3, center=True), paragraph(e.description, center=True)] for e in row])
        for row in _chunks(s.elements, 4)
    ]
    return group([heading(s.titre, center=True), *rows], background=SECONDAIRE, text=SOMBRE)


def render_equipe(s: Equipe) -> str:
    rows = [
        columns([[image(m.image), heading(m.nom, level=3), paragraph(m.role)] for m in row])
        for row in _chunks(s.membres, 3)
    ]
    return group([heading(s.titre, center=True), *rows])


def render_temoignages(s: Temoignages) -> str:
    quotes = [
        "<!-- wp:quote -->\n"
        f'<blockquote class="wp-block-quote">{paragraph(t.citation)}<cite>{escape(t.auteur)}</cite></blockquote>\n'
        "<!-- /wp:quote -->"
        for t in s.elements
    ]
    return group([heading(s.titre, center=True), *quotes])


def render_galerie(s: Galerie) -> str:
    imgs = [image(i) for i in s.images]
    imgs = [i for i in imgs if i]
    if not imgs:
        return ""
    gallery = (
        '<!-- wp:gallery {"linkTo":"none"} -->\n'
        '<figure class="wp-block-gallery has-nested-images columns-default is-cropped">'
        + "\n\n".join(imgs)
        + "</figure>\n<!-- /wp:gallery -->"
    )
    return group([heading(s.titre, center=True), gallery])


def render_faq(s: Faq) -> str:
    items = [
        "<!-- wp:details -->\n"
        f'<details class="wp-block-details"><summary>{escape(q.question)}</summary>{paragraph(q.reponse)}</details>\n'
        "<!-- /wp:details -->"
        for q in s.elements
    ]
    return group([heading(s.titre), *items])


def render_appel_action(s: AppelAction) -> str:
    return group(
        [heading(s.titre, center=True), paragraph(s.texte, center=True), buttons(s.bouton, center=True, on_secondary=True)],
        background=SECONDAIRE,
        text=SOMBRE,
    )


def render_contact(s: Contact) -> str:
    lignes = []
    if s.adresse:
        lignes.append(f"Adresse : {s.adresse}")
    if s.telephone:
        lignes.append(f"Téléphone : {s.telephone}")
    if s.email:
        lignes.append(f"E-mail : {s.email}")
    gauche = [heading(s.titre), bullet_list(lignes) if lignes else ""]
    if s.whatsapp:
        gauche.append(buttons(Bouton(libelle="Écrire sur WhatsApp", cible="whatsapp", valeur=s.whatsapp)))
    droite = [heading("Horaires", level=3), bullet_list(s.horaires)] if s.horaires else []
    return group([columns([gauche, droite]) if droite else "\n\n".join(b for b in gauche if b)])


def render_don(s: Don) -> str:
    return group(
        [
            heading(s.titre, center=True),
            paragraph(s.texte, center=True),
            paragraph(f"{s.operateur} : {s.numero_mobile_money}", center=True),
        ],
        background=PRINCIPAL,
        text=CLAIR,
    )


def render_actualites(s: Actualites) -> str:
    latest = f'<!-- wp:latest-posts {{"postsToShow":{s.nombre},"displayPostDate":true}} /-->'
    return group([heading(s.titre), latest])


RENDERERS = {
    "accroche": render_accroche,
    "a_propos": render_a_propos,
    "services": render_services,
    "chiffres": render_chiffres,
    "equipe": render_equipe,
    "temoignages": render_temoignages,
    "galerie": render_galerie,
    "faq": render_faq,
    "appel_action": render_appel_action,
    "contact": render_contact,
    "don": render_don,
    "actualites": render_actualites,
}


def render_page(page: Page) -> str:
    blocks = [RENDERERS[section.type](section) for section in page.sections]
    return "\n\n".join(b for b in blocks if b)


def render_site(plan: SitePlan) -> dict[str, str]:
    """Renvoie le contenu de chaque page, indexé par slug."""
    return {page.slug: render_page(page) for page in plan.pages}


def global_styles(plan: SitePlan) -> dict:
    """Styles globaux à envoyer à WordPress : palette du client et police."""
    return {
        "settings": {
            "color": {
                "palette": {
                    "custom": [
                        {"slug": PRINCIPAL, "name": "Principale", "color": plan.style.couleur_principale},
                        {"slug": SECONDAIRE, "name": "Secondaire", "color": plan.style.couleur_secondaire},
                        {"slug": CLAIR, "name": "Clair", "color": "#FFFFFF"},
                        {"slug": SOMBRE, "name": "Sombre", "color": "#1A1A1A"},
                    ]
                }
            }
        },
        "styles": {
            "typography": {"fontFamily": FONTS[plan.style.ambiance]},
            "elements": {
                "button": {
                    "color": {
                        "background": f"var(--wp--preset--color--{SECONDAIRE})",
                        "text": f"var(--wp--preset--color--{SOMBRE})",
                    }
                },
                "link": {"color": {"text": f"var(--wp--preset--color--{PRINCIPAL})"}},
            },
        },
    }
