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

from .langues import SITE, site_text
from .plan import (
    Accroche,
    Actualites,
    AppelAction,
    APropos,
    Bouton,
    Chiffres,
    Contact,
    Don,
    Etapes,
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
DOUX = "youpii-doux"  # teinte très claire de la couleur principale, pour les fonds alternés


def tint(hex_color: str, amount: float = 0.9) -> str:
    """Mélange une couleur avec du blanc (amount = part de blanc)."""
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    mix = [round(c + (255 - c) * amount) for c in (r, g, b)]
    return "#" + "".join(f"{c:02X}" for c in mix)

# Polices par ambiance. Elles sont chargées par le thème Youpii
# (et par l'aperçu local) depuis Google Fonts, avec une police système en secours.
def soft_background(hex_color: str) -> str:
    """Gris très clair, à peine teinté de la couleur principale, pour les fonds alternés."""
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    base = (244, 246, 248)
    mix = [round(x * 0.96 + c * 0.04) for x, c in zip(base, (r, g, b))]
    return "#" + "".join(f"{c:02X}" for c in mix)


FONTS = {
    "moderne": {"texte": "Poppins, system-ui, sans-serif", "titres": "Poppins, system-ui, sans-serif"},
    "classique": {
        "texte": "'Source Sans 3', system-ui, sans-serif",
        "titres": "'Playfair Display', Georgia, serif",
    },
    "chaleureux": {"texte": "Nunito, system-ui, sans-serif", "titres": "Nunito, system-ui, sans-serif"},
}
# Polices du style (plan.Style.police_titres / police_texte) : pile CSS et graisses existantes
# chez Google Fonts (une graisse absente fait échouer tout le lien).
FONT_SPECS = {
    "Poppins": ("Poppins, system-ui, sans-serif", "400;600;700;800"),
    "Montserrat": ("Montserrat, system-ui, sans-serif", "400;600;700;800"),
    "Raleway": ("Raleway, system-ui, sans-serif", "400;600;700;800"),
    "Outfit": ("Outfit, system-ui, sans-serif", "400;600;700;800"),
    "Space Grotesk": ("'Space Grotesk', system-ui, sans-serif", "400;500;600;700"),
    "Oswald": ("Oswald, 'Arial Narrow', sans-serif", "400;500;600;700"),
    "Bebas Neue": ("'Bebas Neue', Impact, sans-serif", "400"),
    "Playfair Display": ("'Playfair Display', Georgia, serif", "400;600;700;800"),
    "DM Serif Display": ("'DM Serif Display', Georgia, serif", "400"),
    "Lora": ("Lora, Georgia, serif", "400;600;700"),
    "Merriweather": ("Merriweather, Georgia, serif", "400;700;900"),
    "Nunito": ("Nunito, system-ui, sans-serif", "400;600;700;800"),
    "Fredoka": ("Fredoka, system-ui, sans-serif", "400;500;600;700"),
    "Inter": ("Inter, system-ui, sans-serif", "400;500;600;700"),
    "Open Sans": ("'Open Sans', system-ui, sans-serif", "400;600;700"),
    "Lato": ("Lato, system-ui, sans-serif", "400;700"),
    "Roboto": ("Roboto, system-ui, sans-serif", "400;500;700"),
    "DM Sans": ("'DM Sans', system-ui, sans-serif", "400;500;700"),
    "Source Sans 3": ("'Source Sans 3', system-ui, sans-serif", "400;600;700"),
}
AMBIANCE_FONTS = {"moderne": ("Poppins", "Poppins"), "classique": ("Playfair Display", "Source Sans 3"), "chaleureux": ("Nunito", "Nunito")}


def font_choice(style) -> tuple[str, str]:
    """(police des titres, police du texte), d'après le style ou, à défaut, l'ambiance."""
    titres, texte = AMBIANCE_FONTS[style.ambiance]
    return (style.police_titres or titres, style.police_texte or texte)


def fonts_for(style) -> dict:
    """Piles CSS des titres et du texte, et paramètres du lien Google Fonts."""
    titres, texte = font_choice(style)
    families = []
    for name in dict.fromkeys([titres, texte]):
        families.append(f"family={name.replace(' ', '+')}:wght@{FONT_SPECS[name][1]}")
    return {"titres": FONT_SPECS[titres][0], "texte": FONT_SPECS[texte][0], "google": "&".join(families)}


GOOGLE_FONTS = {
    "moderne": "family=Poppins:wght@400;600;700;800",
    "classique": "family=Playfair+Display:wght@600;700;800&family=Source+Sans+3:wght@400;600;700",
    "chaleureux": "family=Nunito:wght@400;600;700;800",
}

SECTION_PADDING = {
    "spacing": {"padding": {"top": "var:preset|spacing|70", "bottom": "var:preset|spacing|70"}}
}


# --- Blocs élémentaires -------------------------------------------------------


def escape(text: str) -> str:
    """Échappe un texte affiché. Les apostrophes restent telles quelles, comme dans l'éditeur."""
    return _escape(text, quote=False)


def attr(text: str) -> str:
    """Échappe une valeur d'attribut HTML (entre guillemets doubles)."""
    return _escape(text, quote=False).replace('"', "&quot;")


def _attrs(attrs: dict | None) -> str:
    """Attributs JSON d'un bloc, placés dans un commentaire HTML. Comme WordPress
    (serialize_block_attributes), on encode < > & " pour qu'un texte (texte alternatif
    d'une photo...) ne puisse jamais fermer le commentaire et injecter du HTML."""
    if not attrs:
        return ""
    text = json.dumps(attrs, ensure_ascii=False, separators=(",", ":"))
    for char, code in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), ('\\"', "\\u0022")):
        text = text.replace(char, code)
    return " " + text


def _style_attr(style: dict | None) -> str:
    """Reproduit le style en ligne que l'éditeur écrit pour ces attributs (même ordre)."""
    if not style:
        return ""
    rules = []
    radius = style.get("border", {}).get("radius")
    if radius:
        rules.append(f"border-radius:{radius}")
    padding = style.get("spacing", {}).get("padding", {})
    for side, value in padding.items():
        css = re.sub(r"^var:preset\|spacing\|(\w+)$", r"var(--wp--preset--spacing--\1)", value)
        rules.append(f"padding-{side}:{css}")
    return f' style="{";".join(rules)}"' if rules else ""


def _cls(base: str, class_name: str | None) -> tuple[dict, str]:
    """Attributs et classes d'un bloc avec une classe CSS Youpii optionnelle."""
    return ({"className": class_name} if class_name else {}), (f"{base} {class_name}" if class_name else base)


def heading(text: str, level: int = 2, center: bool = False, class_name: str | None = None) -> str:
    attrs: dict = {}
    classes = "wp-block-heading"
    if center:
        attrs["textAlign"] = "center"
        classes += " has-text-align-center"
    if level != 2:
        attrs["level"] = level
    if class_name:
        attrs["className"] = class_name
        classes += " " + class_name
    return (
        f"<!-- wp:heading{_attrs(attrs)} -->\n"
        f'<h{level} class="{classes}">{escape(text)}</h{level}>\n'
        "<!-- /wp:heading -->"
    )


def paragraph(text: str, center: bool = False, class_name: str | None = None) -> str:
    attrs: dict = {}
    classes = []
    if center:
        attrs["align"] = "center"
        classes.append("has-text-align-center")
    if class_name:
        attrs["className"] = class_name
        classes.append(class_name)
    cls = f' class="{" ".join(classes)}"' if classes else ""
    return f"<!-- wp:paragraph{_attrs(attrs)} -->\n<p{cls}>{escape(text)}</p>\n<!-- /wp:paragraph -->"


def image(img: Image, class_name: str | None = None) -> str:
    """Bloc image, ou chaîne vide si aucune image n'a pu être trouvée."""
    if not img.url:
        return ""
    attrs = {"sizeSlug": "large", **({"className": class_name} if class_name else {})}
    classes = "wp-block-image size-large" + (f" {class_name}" if class_name else "")
    return (
        f"<!-- wp:image{_attrs(attrs)} -->\n"
        f'<figure class="{classes}"><img src="{attr(img.url)}" alt="{attr(img.alt)}"/></figure>\n'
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


def _button(bouton: Bouton, style: str) -> str:
    """Un bouton. style : « grad » (dégradé), « clair » (blanc), « contour », « principal », « accent »."""
    attrs: dict = {}
    wrapper = "wp-block-button"
    link = "wp-block-button__link"
    if style == "principal":
        attrs = {"backgroundColor": PRINCIPAL, "textColor": CLAIR}
        link += f" has-{CLAIR}-color has-{PRINCIPAL}-background-color has-text-color has-background"
    elif style in ("grad", "clair", "contour"):
        cls = {"grad": "yp-btn-grad", "clair": "yp-btn-light", "contour": "is-style-outline"}[style]
        attrs = {"className": cls}
        wrapper += " " + cls
    extra = ' target="_blank" rel="noreferrer noopener"' if bouton.cible == "whatsapp" else ""
    return (
        f"<!-- wp:button{_attrs(attrs)} -->\n"
        f'<div class="{wrapper}"><a class="{link} wp-element-button" '
        f'href="{attr(button_href(bouton))}"{extra}>{escape(bouton.libelle)}</a></div>\n'
        "<!-- /wp:button -->"
    )


def buttons(*items: tuple[Bouton, str], center: bool = False) -> str:
    attrs = {"layout": {"type": "flex", "justifyContent": "center"}} if center else None
    inner = "\n\n".join(_button(b, style) for b, style in items)
    return f'<!-- wp:buttons{_attrs(attrs)} -->\n<div class="wp-block-buttons">{inner}</div>\n<!-- /wp:buttons -->'


def bullet_list(items: list[str], class_name: str | None = None, item_classes: list[str] | None = None, raw: bool = False) -> str:
    """Liste à puces. raw=True : les éléments sont déjà du HTML (liens)."""
    parts = []
    for i, item in enumerate(items):
        cls = item_classes[i] if item_classes else ""
        content = item if raw else escape(item)
        if cls:
            parts.append(f'<!-- wp:list-item {{"className":"{cls}"}} -->\n<li class="{cls}">{content}</li>\n<!-- /wp:list-item -->')
        else:
            parts.append(f"<!-- wp:list-item -->\n<li>{content}</li>\n<!-- /wp:list-item -->")
    attrs, classes = _cls("wp-block-list", class_name)
    return f'<!-- wp:list{_attrs(attrs)} -->\n<ul class="{classes}">{"".join(parts)}</ul>\n<!-- /wp:list -->'


def paragraph_html(html: str, class_name: str | None = None) -> str:
    """Paragraphe dont le contenu est déjà du HTML sûr (liens construits par le code)."""
    attrs = {"className": class_name} if class_name else {}
    cls = f' class="{class_name}"' if class_name else ""
    return f"<!-- wp:paragraph{_attrs(attrs)} -->\n<p{cls}>{html}</p>\n<!-- /wp:paragraph -->"


def group(
    children: list[str],
    background: str | None = None,
    text: str | None = None,
    style: dict | None = None,
    full: bool = True,
    class_name: str | None = None,
    layout: dict | None = None,
) -> str:
    """Section pleine largeur (ou bloc intérieur si full=False), contenu centré, avec marges."""
    if style is None:
        style = SECTION_PADDING if full else {}
    attrs: dict = {"align": "full"} if full else {}
    if class_name:
        attrs["className"] = class_name
    if style:
        attrs["style"] = style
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
    attrs["layout"] = layout or {"type": "constrained"}
    classes = " ".join(
        ["wp-block-group", *([class_name] if class_name else []), *(["alignfull"] if full else []), *color_classes]
    )
    body = "\n\n".join(c for c in children if c)
    return (
        f"<!-- wp:group{_attrs(attrs)} -->\n"
        f'<div class="{classes}"{_style_attr(style)}>{body}</div>\n'
        "<!-- /wp:group -->"
    )


def columns(cols: list[list[str]], center: bool = False, class_name: str | None = None) -> str:
    attrs: dict = {"verticalAlignment": "center"} if center else {}
    if class_name:
        attrs["className"] = class_name
    cls = "wp-block-columns" + (" are-vertically-aligned-center" if center else "") + (f" {class_name}" if class_name else "")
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


CARD_STYLE = {
    "spacing": {
        "padding": {
            "top": "var:preset|spacing|40",
            "right": "var:preset|spacing|40",
            "bottom": "var:preset|spacing|40",
            "left": "var:preset|spacing|40",
        }
    },
}

HERO_PADDING = {
    "spacing": {"padding": {"top": "var:preset|spacing|80", "bottom": "var:preset|spacing|80"}}
}


def card(children: list[str], class_name: str = "yp-card") -> str:
    """Carte blanche arrondie avec ombre (style dans youpii.css)."""
    return group(children, style=CARD_STYLE, full=False, class_name=class_name)


def section_head(titre: str, intro: str = "", eyebrow: str = "") -> str:
    """Titre de section centré, avec petite étiquette et soulignement de couleur."""
    parts = [
        paragraph(eyebrow, center=True, class_name="yp-eyebrow") if eyebrow else "",
        heading(titre, center=True),
        paragraph(intro, center=True, class_name="yp-lead") if intro else "",
    ]
    return group(parts, full=False, class_name="yp-section-head")


def html_block(markup: str) -> str:
    return f"<!-- wp:html -->\n{markup}\n<!-- /wp:html -->"


def cover(img: Image, children: list[str], class_name: str = "yp-hero") -> str:
    """Bannière plein écran : photo de fond assombrie par un dégradé (CSS), texte blanc par-dessus."""
    attrs = {
        "url": img.url,
        "alt": img.alt,
        "dimRatio": 80,
        "overlayColor": SOMBRE,
        "isUserOverlayColor": True,
        "align": "full",
        "className": class_name,
        "layout": {"type": "constrained"},
    }
    inner = "\n\n".join(c for c in children if c)
    return (
        f"<!-- wp:cover{_attrs(attrs)} -->\n"
        f'<div class="wp-block-cover alignfull {class_name}">'
        f'<span aria-hidden="true" class="wp-block-cover__background has-{SOMBRE}-background-color '
        'has-background-dim-80 has-background-dim"></span>'
        f'<img class="wp-block-cover__image-background" alt="{attr(img.alt)}" src="{attr(img.url)}" '
        'data-object-fit="cover"/>'
        f'<div class="wp-block-cover__inner-container">{inner}</div></div>\n'
        "<!-- /wp:cover -->"
    )


# --- Sections -----------------------------------------------------------------


def _hero_buttons(s: Accroche) -> str:
    items = [(s.bouton, "grad")]
    if s.bouton_secondaire:
        items.append((s.bouton_secondaire, "contour"))
    return buttons(*items)


def render_accroche(s: Accroche, tinted: bool = False, style=None, **_) -> str:
    """Bannière d'accueil, selon style.accroche :
    photo (photo assombrie, texte à gauche), centre (photo, texte centré),
    partage (fond clair, texte et photo côte à côte), couleur (aplat de couleur)."""
    variant = getattr(style, "accroche", "photo")
    centered = variant == "centre"
    texte = group(
        [
            paragraph(s.surtitre, center=centered, class_name="yp-eyebrow") if s.surtitre else "",
            heading(s.titre, level=1, center=centered),
            paragraph(s.sous_titre, center=centered, class_name="yp-lead"),
            _hero_buttons(s),
            bullet_list(s.atouts, class_name="yp-chips") if s.atouts else "",
        ],
        full=False,
        class_name="yp-hero-text",
        layout={"type": "default"},
    )
    if variant == "partage" and s.image.url:
        photo = image(s.image, class_name="yp-photo")
        return group([columns([[texte], [photo]], center=True, class_name="yp-split")],
                     background=DOUX, style=HERO_PADDING, class_name="yp-hero yp-hero--partage")
    if variant == "couleur" or not s.image.url:
        extra = " yp-hero--couleur" if variant == "couleur" else ""
        return group([texte], background=SOMBRE, text=CLAIR, style=HERO_PADDING, class_name=f"yp-hero yp-hero--plein{extra}")
    return cover(s.image, [texte], class_name="yp-hero yp-hero--centre" if centered else "yp-hero")


def page_banner(page: Page, lang: str = "fr") -> str:
    """Bandeau sombre en haut des pages intérieures : titre et fil d'Ariane."""
    crumbs = f'<a href="/">{escape(site_text(lang, "accueil"))}</a> › {escape(page.titre)}'
    return group(
        [heading(page.titre, level=1), paragraph_html(crumbs, class_name="yp-crumbs")],
        background=SOMBRE,
        text=CLAIR,
        style={"spacing": {"padding": {"top": "var:preset|spacing|70", "bottom": "var:preset|spacing|60"}}},
        class_name="yp-banner",
    )


def _bg(tinted: bool) -> str | None:
    return DOUX if tinted else None


def render_a_propos(s: APropos, tinted: bool = False, **_) -> str:
    texte = [
        heading(s.titre, class_name="yp-title-left"),
        *[paragraph(p) for p in s.paragraphes],
        bullet_list(s.points, class_name="yp-chips") if s.points else "",
        buttons((s.bouton, "grad")) if s.bouton else "",
    ]
    img = image(s.image, class_name="yp-photo")
    if not img:
        return group([group(texte, full=False, class_name="yp-narrow")], background=_bg(tinted))
    cols = [texte, [img]] if s.image_a_droite else [[img], texte]
    return group([columns(cols, center=True, class_name="yp-split")], background=_bg(tinted))


def render_services(s: Services, tinted: bool = False, **_) -> str:
    cartes = [
        card([heading(e.titre, level=3), paragraph(e.description)], class_name=f"yp-card yp-i-{e.icone}")
        for e in s.elements
    ]
    per_row = 2 if len(cartes) == 4 else 3
    rows = [columns([[c] for c in row], class_name="yp-grid") for row in _chunks(cartes, per_row)]
    cta = buttons((s.bouton, "grad"), center=True) if s.bouton else ""
    return group([section_head(s.titre, s.introduction), *rows, cta], background=_bg(tinted), class_name="yp-cards")


def render_etapes(s: Etapes, tinted: bool = False, **_) -> str:
    steps = [
        [
            group(
                [
                    paragraph(f"{i:02d}", center=True, class_name="yp-step-num"),
                    heading(e.titre, level=3, center=True),
                    paragraph(e.description, center=True),
                ],
                full=False,
                class_name="yp-step",
            )
        ]
        for i, e in enumerate(s.elements, 1)
    ]
    return group([section_head(s.titre), columns(steps, class_name="yp-grid")], background=_bg(tinted), class_name="yp-steps")


def render_chiffres(s: Chiffres, tinted: bool = False, **_) -> str:
    rows = [
        columns(
            [
                [
                    group(
                        [heading(e.titre, level=3, center=True, class_name="yp-stat-value"), paragraph(e.description, center=True)],
                        full=False,
                        class_name="yp-stat",
                    )
                ]
                for e in row
            ]
        )
        for row in _chunks(s.elements, 4)
    ]
    return group([section_head(s.titre), *rows], background=SOMBRE, text=CLAIR, class_name="yp-stats")


def render_equipe(s: Equipe, tinted: bool = False, **_) -> str:
    rows = [
        columns(
            [
                [card([image(m.image, class_name="yp-avatar"), heading(m.nom, level=3, center=True), paragraph(m.role, center=True)])]
                for m in row
            ],
            class_name="yp-grid",
        )
        for row in _chunks(s.membres, 3)
    ]
    return group([section_head(s.titre), *rows], background=_bg(tinted))


def render_temoignages(s: Temoignages, tinted: bool = False, **_) -> str:
    quotes = [
        card(
            [
                "<!-- wp:quote -->\n"
                f'<blockquote class="wp-block-quote">{paragraph(t.citation)}<cite>{escape(t.auteur)}</cite></blockquote>\n'
                "<!-- /wp:quote -->"
            ],
            class_name="yp-card yp-quote",
        )
        for t in s.elements
    ]
    rows = [columns([[q] for q in row], class_name="yp-grid") for row in _chunks(quotes, 3)]
    return group([section_head(s.titre), *rows], background=_bg(tinted))


def render_galerie(s: Galerie, tinted: bool = False, **_) -> str:
    imgs = [image(i) for i in s.images]
    imgs = [i for i in imgs if i]
    if not imgs:
        return ""
    gallery = (
        '<!-- wp:gallery {"linkTo":"none","className":"yp-gallery"} -->\n'
        '<figure class="wp-block-gallery has-nested-images columns-default is-cropped yp-gallery">'
        + "\n\n".join(imgs)
        + "</figure>\n<!-- /wp:gallery -->"
    )
    return group([section_head(s.titre), gallery], background=_bg(tinted))


def render_faq(s: Faq, tinted: bool = False, **_) -> str:
    items = [
        '<!-- wp:details {"className":"yp-faq-item"} -->\n'
        f'<details class="wp-block-details yp-faq-item"><summary>{escape(q.question)}</summary>{paragraph(q.reponse)}</details>\n'
        "<!-- /wp:details -->"
        for q in s.elements
    ]
    return group([section_head(s.titre), group(items, full=False, class_name="yp-narrow")], background=_bg(tinted))


def render_appel_action(s: AppelAction, tinted: bool = False, **_) -> str:
    return group(
        [
            heading(s.titre, center=True),
            paragraph(s.texte, center=True, class_name="yp-lead"),
            buttons((s.bouton, "clair"), center=True),
        ],
        background=PRINCIPAL,
        text=CLAIR,
        style=HERO_PADDING,
        class_name="yp-cta",
    )


CONTACT_FORM = """<form class="yp-form" method="post" action="/?rest_route=/youpii/v1/contact">
<p class="yp-form-msg yp-form-ok" id="yp-envoye">%(form_ok)s</p>
<p class="yp-form-msg yp-form-err" id="yp-erreur">%(form_err)s</p>
<div class="yp-form-row"><label>%(form_nom)s<input name="nom" required autocomplete="name"></label>
<label>%(form_tel)s<input name="telephone" type="tel" autocomplete="tel" placeholder="+229 01 ..."></label></div>
<label>%(form_email)s<input name="email" type="email" autocomplete="email"></label>
<label>%(form_message)s<textarea name="message" rows="5" required placeholder="%(form_placeholder)s"></textarea></label>
<label class="yp-hp" aria-hidden="true">-<input name="site_web" tabindex="-1" autocomplete="off"></label>
<input type="hidden" name="retour" value="/%(slug)s/">
<button type="submit">%(form_envoyer)s</button>
</form>"""


def contact_form(slug: str, lang: str = "fr") -> str:
    texts = {k: attr(v) for k, v in SITE[lang if lang in SITE else "fr"].items() if k.startswith("form_")}
    return CONTACT_FORM % {"slug": attr(slug), **texts}


def contact_lines(s: Contact) -> tuple[list[str], list[str]]:
    """Lignes de coordonnées et classes d'icône correspondantes."""
    lignes, icones = [], []
    for value, icone in ((s.adresse, "lieu"), (s.telephone, "telephone"), (s.email, "email")):
        if value:
            lignes.append(value)
            icones.append(f"yp-i-{icone}")
    for h in s.horaires:
        lignes.append(h)
        icones.append("yp-i-horloge")
    return lignes, icones


def render_contact(s: Contact, tinted: bool = False, slug: str = "contact", lang: str = "fr", **_) -> str:
    lignes, icones = contact_lines(s)
    infos = [
        heading(site_text(lang, "coordonnees"), level=3),
        bullet_list(lignes, class_name="yp-contact-list", item_classes=icones) if lignes else "",
    ]
    if s.whatsapp:
        infos.append(buttons((Bouton(libelle=site_text(lang, "ecrire_whatsapp"), cible="whatsapp", valeur=s.whatsapp), "grad")))
    cols = [[card(infos, class_name="yp-card yp-contact-card")]]
    if s.formulaire:
        form = card([heading(site_text(lang, "envoyez_message"), level=3), html_block(contact_form(slug, lang))])
        cols = [cols[0], [form]]
    return group([section_head(s.titre), columns(cols, class_name="yp-contact")], background=_bg(tinted))


def render_don(s: Don, tinted: bool = False, **_) -> str:
    return group(
        [
            heading(s.titre, center=True),
            paragraph(s.texte, center=True, class_name="yp-lead"),
            paragraph(f"{s.operateur} : {s.numero_mobile_money}", center=True, class_name="yp-don-numero"),
        ],
        background=PRINCIPAL,
        text=CLAIR,
        style=HERO_PADDING,
        class_name="yp-cta",
    )


def post_card(lang: str, title_level: int = 3) -> str:
    """Modèle d'un article dans une liste (Query Loop) : image, catégorie, titre, date, extrait."""
    more = escape(site_text(lang, "lire_suite"))
    return (
        '<!-- wp:group {"className":"yp-post","layout":{"type":"default"}} -->\n'
        '<div class="wp-block-group yp-post">'
        '<!-- wp:post-featured-image {"isLink":true,"aspectRatio":"16/10","className":"yp-post-img"} /-->\n'
        '<!-- wp:group {"className":"yp-post-body","layout":{"type":"default"}} -->\n'
        '<div class="wp-block-group yp-post-body">'
        '<!-- wp:post-terms {"term":"category","className":"yp-post-cat"} /-->\n'
        f'<!-- wp:post-title {{"level":{title_level},"isLink":true,"className":"yp-post-title"}} /-->\n'
        '<!-- wp:post-date {"className":"yp-post-date"} /-->\n'
        f'<!-- wp:post-excerpt {_attrs({"moreText": more, "excerptLength": 24, "className": "yp-post-excerpt"})} /-->'
        '</div>\n<!-- /wp:group --></div>\n<!-- /wp:group -->'
    )


def query_pagination(lang: str) -> str:
    """Pagination numérotée (précédent, 1 2 3, suivant)."""
    prev = _attrs({"label": site_text(lang, "precedent")})
    nxt = _attrs({"label": site_text(lang, "suivant")})
    return (
        '<!-- wp:query-pagination {"paginationArrow":"arrow","className":"yp-pagination",'
        '"layout":{"type":"flex","justifyContent":"center"}} -->\n'
        f"<!-- wp:query-pagination-previous{prev} /-->\n"
        '<!-- wp:query-pagination-numbers {"midSize":1} /-->\n'
        f"<!-- wp:query-pagination-next{nxt} /-->\n"
        "<!-- /wp:query-pagination -->"
    )


def posts_query(lang: str, per_page: int, paginate: bool, inherit: bool = False, query_id: int = 1,
                title_level: int = 3, empty: str = "") -> str:
    """Boucle d'articles (bloc Query) : cartes ou liste selon le style (classe yp-posts)."""
    query = {"perPage": per_page, "pages": 0, "offset": 0, "postType": "post", "order": "desc",
             "orderBy": "date", "inherit": inherit}
    attrs = {"queryId": query_id, "query": query, "className": "yp-posts"}
    no_results = (
        "<!-- wp:query-no-results -->\n"
        + paragraph_html(escape(empty or site_text(lang, "aucun_article")), class_name="yp-posts-vide")
        + "\n<!-- /wp:query-no-results -->"
    )
    return (
        f"<!-- wp:query{_attrs(attrs)} -->\n"
        '<div class="wp-block-query yp-posts">'
        '<!-- wp:post-template {"className":"yp-posts-grid","layout":{"type":"grid","columnCount":3}} -->\n'
        f"{post_card(lang, title_level)}\n"
        "<!-- /wp:post-template -->\n"
        + (query_pagination(lang) + "\n" if paginate else "")
        + no_results
        + "</div>\n<!-- /wp:query -->"
    )


def render_actualites(s: Actualites, tinted: bool = False, lang: str = "fr", **_) -> str:
    return group([section_head(s.titre), posts_query(lang, s.nombre, s.pagination)], background=_bg(tinted))


def seo_data(plan: SitePlan) -> dict:
    """Données pour les moteurs de recherche, lues par le thème (balises meta, Open Graph,
    données structurées schema.org) : nom, description, coordonnées, photo principale."""
    from .plan import iter_images

    contact = next((sec for p in plan.pages for sec in p.sections if isinstance(sec, Contact)), None)
    image = next((img.url for img in iter_images(plan) if img.url and img.url.startswith("http")), "")
    data = {
        "type": "LocalBusiness" if contact and contact.adresse else "Organization",
        "name": plan.nom,
        "description": plan.pages[0].description or plan.slogan,
        "image": image,
    }
    if contact:
        data.update({k: v for k, v in (("telephone", contact.telephone), ("email", contact.email),
                                       ("address", contact.adresse)) if v})
    return data


def render_blog_template(lang: str = "fr") -> str:
    """Modèle « index » du thème (archives, catégories, recherche), écrit à la publication
    dans la langue du site : titre de l'archive, articles en cartes ou liste, pagination.
    La version française est aussi le fichier templates/index.html du thème."""
    main = (
        '<!-- wp:group {"tagName":"main","className":"yp-main yp-blog","style":{"spacing":{"padding":'
        '{"top":"var:preset|spacing|60","bottom":"var:preset|spacing|70"}}},"layout":{"type":"constrained"}} -->\n'
        '<main class="wp-block-group yp-main yp-blog" style="padding-top:var(--wp--preset--spacing--60);'
        'padding-bottom:var(--wp--preset--spacing--70)">'
        '<!-- wp:query-title {"type":"archive","showPrefix":false,"className":"yp-blog-title"} /-->\n'
        '<!-- wp:query-title {"type":"search","className":"yp-blog-title"} /-->\n'
        '<!-- wp:term-description {"className":"yp-lead"} /-->\n'
        + posts_query(lang, 9, True, inherit=True, query_id=0, title_level=2, empty=site_text(lang, "rien_trouve"))
        + "</main>\n<!-- /wp:group -->"
    )
    return (
        '<!-- wp:template-part {"slug":"header","tagName":"header"} /-->\n\n'
        + main
        + '\n\n<!-- wp:template-part {"slug":"footer","tagName":"footer"} /-->'
    )


# --- En-tête et pied de page (parties du thème Youpii) ---------------------------


def _page_link(page: Page) -> str:
    return f'<a href="{_href(page)}">{escape(page.titre)}</a>'


def header_cta(plan: SitePlan) -> Bouton | None:
    whatsapp = site_whatsapp(plan)
    if whatsapp:
        return Bouton(libelle=site_text(plan.langue, "nous_ecrire"), cible="whatsapp", valeur=whatsapp)
    for page in plan.pages:
        if any(sec.type == "contact" for sec in page.sections):
            return Bouton(libelle=page.titre, cible="page", valeur=page.slug)
    return None


def menu_tree(plan: SitePlan) -> list[tuple[Page, list[Page]]]:
    """Menu principal : pages sans parent, chacune avec ses sous-pages (un seul niveau)."""
    children: dict[str, list[Page]] = {}
    for page in plan.pages:
        if page.parent:
            children.setdefault(page.parent, []).append(page)
    return [(page, children.get(page.slug, [])) for page in plan.pages if not page.parent]


def _href(page: Page) -> str:
    return "/" if page.slug == "accueil" else f"/{page.slug}/"


def navigation_block(plan: SitePlan) -> str:
    """Bloc Navigation de WordPress : modifiable dans l'éditeur de site, sous-menus
    ouverts au survol, menu « hamburger » sur téléphone."""
    items = []
    for page, subs in menu_tree(plan):
        link = {"label": escape(page.titre), "url": _href(page), "kind": "custom"}
        if subs:
            inner = "\n".join(
                f"<!-- wp:navigation-link{_attrs({'label': escape(s.titre), 'url': _href(s), 'kind': 'custom'})} /-->"
                for s in subs
            )
            items.append(f"<!-- wp:navigation-submenu{_attrs(link)} -->\n{inner}\n<!-- /wp:navigation-submenu -->")
        else:
            items.append(f"<!-- wp:navigation-link{_attrs({**link, 'isTopLevelLink': True})} /-->")
    attrs = {
        "className": "yp-wpnav",
        "overlayMenu": "mobile",
        "openSubmenusOnClick": False,
        "showSubmenuIcon": True,
        "layout": {"type": "flex", "justifyContent": "right", "flexWrap": "nowrap"},
    }
    return f"<!-- wp:navigation{_attrs(attrs)} -->\n" + "\n".join(items) + "\n<!-- /wp:navigation -->"


def static_nav(plan: SitePlan) -> str:
    """Même menu en HTML simple pour l'aperçu (sans JavaScript) : survol en CSS,
    menu repliable <details> sur téléphone."""
    top, mobile = [], []
    for page, subs in menu_tree(plan):
        mobile.append(_page_link(page))
        if subs:
            sub = "".join(f"<li>{_page_link(s)}</li>" for s in subs)
            top.append(f'<li class="yp-has-sub">{_page_link(page)}<ul class="yp-sub">{sub}</ul></li>')
            mobile += [_page_link(s).replace("<a ", '<a class="yp-menu-sub" ', 1) for s in subs]
        else:
            top.append(f"<li>{_page_link(page)}</li>")
    return html_block(
        f'<nav class="yp-nav"><ul>{"".join(top)}</ul></nav>'
        '<details class="yp-menu"><summary aria-label="Menu"><span></span></summary>'
        f'<nav>{"".join(mobile)}</nav></details>'
    )


def render_header(plan: SitePlan, wp: bool = True) -> str:
    """En-tête : nom du site, menu (avec sous-menus au survol), bouton d'action.
    wp=True : bloc Navigation de WordPress ; wp=False : HTML statique pour l'aperçu."""
    cta = header_cta(plan)
    inner = [
        paragraph_html(f'<a href="/">{escape(plan.nom)}<span>.</span></a>', class_name="yp-logo"),
        navigation_block(plan) if wp else static_nav(plan),
        buttons((cta, "grad")) if cta else "",
    ]
    classes = ["yp-header"]
    if plan.style.entete != "sombre":
        classes.append("yp-header--clair")
    if plan.style.entete_disposition != "classique":
        classes.append(f"yp-header--{plan.style.entete_disposition}")
    return group(
        [group(inner, full=False, class_name="yp-header-in", layout={"type": "flex", "flexWrap": "nowrap"})],
        background=SOMBRE if plan.style.entete == "sombre" else CLAIR,
        text=CLAIR if plan.style.entete == "sombre" else SOMBRE,
        style={},
        class_name=" ".join(classes),
    )


def render_footer(plan: SitePlan, year: int) -> str:
    """Pied de page sombre : présentation, pages, coordonnées, horaires."""
    contact = next((sec for p in plan.pages for sec in p.sections if isinstance(sec, Contact)), None)
    col_brand = [
        paragraph_html(f'<a href="/">{escape(plan.nom)}<span>.</span></a>', class_name="yp-logo"),
        paragraph(plan.slogan),
    ]
    cta = header_cta(plan)
    if cta:
        col_brand.append(buttons((cta, "grad")))
    cols = [col_brand, [heading(site_text(plan.langue, "pages"), level=4), bullet_list([_page_link(p) for p in plan.pages], class_name="yp-footer-links", raw=True)]]
    if contact:
        coord = [v for v in (contact.telephone, contact.email, contact.adresse) if v]
        if coord:
            cols.append([heading(site_text(plan.langue, "contact"), level=4), bullet_list(coord, class_name="yp-footer-links")])
        if contact.horaires:
            cols.append([heading(site_text(plan.langue, "horaires"), level=4), bullet_list(contact.horaires, class_name="yp-footer-links")])
    return group(
        [
            columns(cols, class_name="yp-footer-cols"),
            paragraph(f"© {year} {plan.nom}. {site_text(plan.langue, 'droits')}", class_name="yp-footer-bas"),
        ],
        background=SOMBRE if plan.style.entete == "sombre" else DOUX,
        style={},
        class_name="yp-footer" if plan.style.entete == "sombre" else "yp-footer yp-footer--clair",
    )


RENDERERS = {
    "accroche": render_accroche,
    "a_propos": render_a_propos,
    "services": render_services,
    "etapes": render_etapes,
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


# Sections qui ont déjà leur propre fond : elles ne comptent pas dans l'alternance.
COLORED = {"accroche", "chiffres", "appel_action", "don"}


def render_page(page: Page, style=None, lang: str = "fr") -> str:
    """Rend une page. Les sections neutres alternent fond blanc et fond teinté."""
    blocks = []
    if page.slug != "accueil" and (not page.sections or page.sections[0].type != "accroche"):
        blocks.append(page_banner(page, lang))
    neutral_index = 0
    for section in page.sections:
        tinted = False
        if section.type not in COLORED:
            tinted = neutral_index % 2 == 1
            neutral_index += 1
        blocks.append(RENDERERS[section.type](section, tinted=tinted, slug=page.slug, style=style, lang=lang))
    return "\n\n".join(b for b in blocks if b)


def render_site(plan: SitePlan) -> dict[str, str]:
    """Renvoie le contenu de chaque page, indexé par slug."""
    return {page.slug: render_page(page, plan.style, plan.langue) for page in plan.pages}


def site_whatsapp(plan: SitePlan) -> str:
    """Numéro WhatsApp du site (chiffres seuls), pour le bouton flottant. Chaîne vide si inconnu."""
    for page in plan.pages:
        for section in page.sections:
            if isinstance(section, Contact) and section.whatsapp:
                return re.sub(r"\D", "", section.whatsapp)
    for page in plan.pages:
        for section in page.sections:
            for value in section.__dict__.values():
                if isinstance(value, Bouton) and value.cible == "whatsapp":
                    return re.sub(r"\D", "", value.valeur)
    return ""


# Sections colorées (hors en-tête et pied de page) : transitions en biais ou blocs arrondis.
_COLORED = ".wp-block-group.alignfull.has-background:not(.yp-header):not(.yp-footer):not(.yp-hero)"
SEPARATEURS = {
    "biais": (
        f"{_COLORED}{{clip-path:polygon(0 3vw,100% 0,100% calc(100% - 3vw),0 100%);"
        "padding-top:calc(var(--wp--preset--spacing--70) + 3vw)!important;"
        "padding-bottom:calc(var(--wp--preset--spacing--70) + 3vw)!important}"
        ".yp-hero{clip-path:polygon(0 0,100% 0,100% calc(100% - 4vw),0 100%)}"
    ),
    "arrondi": (
        f"{_COLORED}{{clip-path:inset(6px clamp(8px,2vw,24px) round calc(var(--yp-k,1)*36px))}}"
        ".yp-hero{clip-path:inset(0 clamp(8px,2vw,24px) 6px round 0 0 calc(var(--yp-k,1)*44px) calc(var(--yp-k,1)*44px))}"
    ),
}
# Articles en liste : une colonne, image à gauche (au-dessus sur téléphone).
LISTE_ARTICLES = (
    ".yp-posts .yp-posts-grid{grid-template-columns:1fr!important;max-width:900px;margin-left:auto;margin-right:auto}"
    "@media (min-width:700px){.yp-posts .yp-post:has(.yp-post-img){display:grid;grid-template-columns:34% minmax(0,1fr);align-items:stretch}"
    ".yp-posts .yp-post-img{min-width:0;overflow:hidden;height:100%;width:auto!important;aspect-ratio:auto!important}.yp-posts .yp-post-img a{height:100%}"
    ".yp-posts .yp-post-img img{width:100%!important;height:100%!important;min-height:200px;aspect-ratio:auto!important}}"
)
# Espacement des sections : on ajuste les tailles d'espacement du thème.
RYTHMES = {
    "aere": ":root,body{--wp--preset--spacing--70:clamp(4.5rem,11vw,8.5rem);--wp--preset--spacing--60:clamp(3rem,7vw,5rem)}",
    "compact": ":root,body{--wp--preset--spacing--70:clamp(2.5rem,6vw,4rem);--wp--preset--spacing--60:clamp(2rem,4.5vw,3rem)}",
}


def style_css(plan: SitePlan) -> str:
    """CSS propre au site, ajouté aux styles globaux (et à l'aperçu) : variantes du style."""
    st, css = plan.style, []
    if st.coins == "droits":
        css.append(":root{--yp-k:.25;--yp-round:6px}")
    if st.boutons == "plein":
        css.append(":root{--yp-grad:linear-gradient(var(--yp-main),var(--yp-main))}")
    if st.cartes == "bordure":
        css.append(".yp-card{box-shadow:none!important;border:1.5px solid color-mix(in srgb,var(--yp-main) 22%,transparent)!important}"
                   ".yp-card:hover{border-color:var(--yp-main)!important}")
    elif st.cartes == "teinte":
        css.append(".yp-card{background:var(--yp-soft)!important;box-shadow:none!important;border:0!important}"
                   ".has-youpii-doux-background-color .yp-card{background:#fff!important}")
    if st.titres == "majuscules":
        css.append("h1,h2,h3,.yp-logo{text-transform:uppercase;letter-spacing:.03em!important}")
    if st.articles == "liste":
        css.append(LISTE_ARTICLES)
    css.append(SEPARATEURS.get(st.separateurs, ""))
    css.append(RYTHMES.get(st.rythme, ""))
    if font_choice(st)[0] in ("Bebas Neue", "Oswald"):  # polices étroites : un peu plus grandes
        css.append("h1,h2{letter-spacing:.01em!important;font-weight:400!important}h2{font-size:clamp(2.1rem,4vw,3rem)!important}")
    return "".join(css)


def global_styles(plan: SitePlan) -> dict:
    """Styles globaux à envoyer à WordPress : palette du client et polices."""
    fonts = fonts_for(plan.style)
    return {
        "settings": {
            "color": {
                "palette": {
                    "custom": [
                        {"slug": PRINCIPAL, "name": "Principale", "color": plan.style.couleur_principale},
                        {"slug": SECONDAIRE, "name": "Secondaire", "color": plan.style.couleur_secondaire},
                        {"slug": CLAIR, "name": "Clair", "color": "#FFFFFF"},
                        {"slug": SOMBRE, "name": "Sombre", "color": plan.style.couleur_fonce},
                        {"slug": DOUX, "name": "Fond doux", "color": soft_background(plan.style.couleur_principale)},
                    ]
                }
            }
        },
        "styles": {
            "color": {"text": "#3A4252", "background": "#FFFFFF"},
            "typography": {"fontFamily": fonts["texte"], "fontSize": "1.0625rem", "lineHeight": "1.65"},
            "css": style_css(plan),
            "elements": {
                "heading": {"typography": {"fontFamily": fonts["titres"]}, "color": {"text": f"var(--wp--preset--color--{SOMBRE})"}},
                "h1": {"typography": {"fontSize": "clamp(2.4rem, 5.5vw, 3.8rem)", "fontWeight": "800", "lineHeight": "1.08", "letterSpacing": "-0.02em"}},
                "h2": {"typography": {"fontSize": "clamp(1.8rem, 3.6vw, 2.6rem)", "fontWeight": "800", "lineHeight": "1.15", "letterSpacing": "-0.01em"}},
                "h3": {"typography": {"fontSize": "1.25rem", "fontWeight": "700"}},
                "button": {
                    "border": {"radius": "6px" if plan.style.coins == "droits" else "999px"},
                    "typography": {"fontWeight": "700"},
                    "color": {
                        "background": f"var(--wp--preset--color--{SECONDAIRE})",
                        "text": f"var(--wp--preset--color--{SOMBRE})",
                    },
                },
                "link": {"color": {"text": f"var(--wp--preset--color--{PRINCIPAL})"}},
            },
        },
    }
