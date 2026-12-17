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

# Polices par ambiance. Elles sont chargées par l'extension Youpii Passerelle
# (et par l'aperçu local) depuis Google Fonts, avec une police système en secours.
FONTS = {
    "moderne": {"texte": "Poppins, system-ui, sans-serif", "titres": "Poppins, system-ui, sans-serif"},
    "classique": {
        "texte": "'Source Sans 3', system-ui, sans-serif",
        "titres": "'Playfair Display', Georgia, serif",
    },
    "chaleureux": {"texte": "Nunito, system-ui, sans-serif", "titres": "Nunito, system-ui, sans-serif"},
}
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
    return " " + json.dumps(attrs, ensure_ascii=False, separators=(",", ":")) if attrs else ""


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
    """Un bouton. style : « principal » (couleur principale), « accent » (couleur secondaire), « contour »."""
    attrs: dict = {}
    wrapper = "wp-block-button"
    link = "wp-block-button__link"
    if style == "principal":
        attrs = {"backgroundColor": PRINCIPAL, "textColor": CLAIR}
        link += f" has-{CLAIR}-color has-{PRINCIPAL}-background-color has-text-color has-background"
    elif style == "contour":
        attrs = {"className": "is-style-outline"}
        wrapper += " is-style-outline"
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


def bullet_list(items: list[str], class_name: str | None = None) -> str:
    inner = "".join(
        f"<!-- wp:list-item -->\n<li>{escape(item)}</li>\n<!-- /wp:list-item -->" for item in items
    )
    attrs, classes = _cls("wp-block-list", class_name)
    return f'<!-- wp:list{_attrs(attrs)} -->\n<ul class="{classes}">{inner}</ul>\n<!-- /wp:list -->'


def group(
    children: list[str],
    background: str | None = None,
    text: str | None = None,
    style: dict | None = None,
    full: bool = True,
    class_name: str | None = None,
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
    attrs["layout"] = {"type": "constrained"}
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


# --- Sections -----------------------------------------------------------------


def render_accroche(s: Accroche, tinted: bool = False, **_) -> str:
    texte = [
        paragraph(s.surtitre, class_name="yp-eyebrow") if s.surtitre else "",
        heading(s.titre, level=1),
        paragraph(s.sous_titre, class_name="yp-lead"),
        buttons((s.bouton, "principal"), *([(s.bouton_secondaire, "contour")] if s.bouton_secondaire else [])),
        bullet_list(s.atouts, class_name="yp-atouts") if s.atouts else "",
    ]
    img = image(s.image, class_name="yp-hero-img")
    if img:
        return group([columns([texte, [img]], center=True)], background=DOUX, style=HERO_PADDING, class_name="yp-hero")
    # Sans photo : bandeau dégradé dans la couleur principale, texte centré.
    texte = [
        paragraph(s.surtitre, center=True, class_name="yp-eyebrow") if s.surtitre else "",
        heading(s.titre, level=1, center=True),
        paragraph(s.sous_titre, center=True, class_name="yp-lead"),
        buttons((s.bouton, "accent"), *([(s.bouton_secondaire, "contour")] if s.bouton_secondaire else []), center=True),
        bullet_list(s.atouts, class_name="yp-atouts") if s.atouts else "",
    ]
    return group(texte, background=PRINCIPAL, text=CLAIR, style=HERO_PADDING, class_name="yp-hero yp-hero--plein")


def _bg(tinted: bool) -> str | None:
    return DOUX if tinted else None


def render_a_propos(s: APropos, tinted: bool = False, **_) -> str:
    texte = [heading(s.titre, class_name="yp-title-left"), *[paragraph(p) for p in s.paragraphes]]
    img = image(s.image, class_name="yp-photo")
    if not img:
        return group([group(texte, full=False, class_name="yp-narrow")], background=_bg(tinted))
    cols = [texte, [img]] if s.image_a_droite else [[img], texte]
    return group([columns(cols, center=True, class_name="yp-split")], background=_bg(tinted))


def render_services(s: Services, tinted: bool = False, **_) -> str:
    cartes = [card([heading(e.titre, level=3), paragraph(e.description)]) for e in s.elements]
    per_row = 2 if len(cartes) == 4 else 3
    rows = [columns([[c] for c in row], class_name="yp-grid") for row in _chunks(cartes, per_row)]
    cta = buttons((s.bouton, "principal"), center=True) if s.bouton else ""
    return group([section_head(s.titre, s.introduction), *rows, cta], background=_bg(tinted), class_name="yp-cards")


def render_etapes(s: Etapes, tinted: bool = False, **_) -> str:
    steps = [[group([heading(e.titre, level=3, center=True), paragraph(e.description, center=True)], full=False, class_name="yp-step")] for e in s.elements]
    return group([section_head(s.titre), columns(steps, class_name="yp-grid")], background=_bg(tinted), class_name="yp-steps")


def render_chiffres(s: Chiffres, tinted: bool = False, **_) -> str:
    rows = [
        columns(
            [[group([heading(e.titre, level=3, center=True, class_name="yp-stat-value"), paragraph(e.description, center=True)], full=False, class_name="yp-stat")] for e in row]
        )
        for row in _chunks(s.elements, 4)
    ]
    return group([heading(s.titre, center=True), *rows], background=PRINCIPAL, text=CLAIR, class_name="yp-stats")


def render_equipe(s: Equipe, tinted: bool = False, **_) -> str:
    rows = [
        columns([[card([image(m.image, class_name="yp-avatar"), heading(m.nom, level=3, center=True), paragraph(m.role, center=True)])] for m in row], class_name="yp-grid")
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
    box = group(
        [heading(s.titre, center=True), paragraph(s.texte, center=True, class_name="yp-lead"), buttons((s.bouton, "accent"), center=True)],
        background=PRINCIPAL,
        text=CLAIR,
        style=HERO_PADDING,
        full=False,
        class_name="yp-cta",
    )
    return group([box], class_name="yp-cta-wrap")


CONTACT_FORM = """<form class="yp-form" method="post" action="/?rest_route=/youpii/v1/contact">
<p class="yp-form-msg yp-form-ok" id="yp-envoye">Merci ! Votre message est bien arrivé. Nous vous répondons très vite.</p>
<p class="yp-form-msg yp-form-err" id="yp-erreur">Le message n'est pas parti. Vérifiez votre nom, votre message et un moyen de vous joindre.</p>
<div class="yp-form-row"><label>Votre nom<input name="nom" required autocomplete="name"></label>
<label>Téléphone ou WhatsApp<input name="telephone" type="tel" autocomplete="tel" placeholder="+229 01 ..."></label></div>
<label>E-mail<input name="email" type="email" autocomplete="email"></label>
<label>Votre message<textarea name="message" rows="5" required placeholder="Décrivez votre besoin en quelques mots"></textarea></label>
<label class="yp-hp" aria-hidden="true">Ne pas remplir<input name="site_web" tabindex="-1" autocomplete="off"></label>
<input type="hidden" name="retour" value="/%(slug)s/">
<button type="submit">Envoyer le message</button>
</form>"""


def render_contact(s: Contact, tinted: bool = False, slug: str = "contact", **_) -> str:
    lignes = []
    if s.adresse:
        lignes.append(f"📍 {s.adresse}")
    if s.telephone:
        lignes.append(f"📞 {s.telephone}")
    if s.email:
        lignes.append(f"✉️ {s.email}")
    infos = [heading("Nos coordonnées", level=3), bullet_list(lignes, class_name="yp-contact-list") if lignes else ""]
    if s.horaires:
        infos += [heading("Horaires", level=3), bullet_list(s.horaires, class_name="yp-contact-list")]
    if s.whatsapp:
        infos.append(buttons((Bouton(libelle="Écrire sur WhatsApp", cible="whatsapp", valeur=s.whatsapp), "principal")))
    cols = [[card(infos, class_name="yp-card yp-contact-card")]]
    if s.formulaire:
        form = card([heading("Envoyez-nous un message", level=3), html_block(CONTACT_FORM % {"slug": attr(slug)})])
        cols = [cols[0], [form]]
    return group([section_head(s.titre), columns(cols, class_name="yp-contact")], background=_bg(tinted))


def render_don(s: Don, tinted: bool = False, **_) -> str:
    box = group(
        [
            heading(s.titre, center=True),
            paragraph(s.texte, center=True, class_name="yp-lead"),
            paragraph(f"{s.operateur} : {s.numero_mobile_money}", center=True, class_name="yp-don-numero"),
        ],
        background=PRINCIPAL,
        text=CLAIR,
        style=HERO_PADDING,
        full=False,
        class_name="yp-cta",
    )
    return group([box], class_name="yp-cta-wrap")


def render_actualites(s: Actualites, tinted: bool = False, **_) -> str:
    latest = f'<!-- wp:latest-posts {{"postsToShow":{s.nombre},"displayPostDate":true}} /-->'
    return group([section_head(s.titre), latest], background=_bg(tinted))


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


def render_page(page: Page) -> str:
    """Rend une page. Les sections neutres alternent fond blanc et fond teinté."""
    blocks = []
    neutral_index = 0
    for section in page.sections:
        tinted = False
        if section.type not in COLORED:
            tinted = neutral_index % 2 == 1
            neutral_index += 1
        blocks.append(RENDERERS[section.type](section, tinted=tinted, slug=page.slug))
    return "\n\n".join(b for b in blocks if b)


def render_site(plan: SitePlan) -> dict[str, str]:
    """Renvoie le contenu de chaque page, indexé par slug."""
    return {page.slug: render_page(page) for page in plan.pages}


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


def global_styles(plan: SitePlan) -> dict:
    """Styles globaux à envoyer à WordPress : palette du client et polices."""
    fonts = FONTS[plan.style.ambiance]
    return {
        "settings": {
            "color": {
                "palette": {
                    "custom": [
                        {"slug": PRINCIPAL, "name": "Principale", "color": plan.style.couleur_principale},
                        {"slug": SECONDAIRE, "name": "Secondaire", "color": plan.style.couleur_secondaire},
                        {"slug": CLAIR, "name": "Clair", "color": "#FFFFFF"},
                        {"slug": SOMBRE, "name": "Sombre", "color": "#101828"},
                        {"slug": DOUX, "name": "Fond doux", "color": tint(plan.style.couleur_principale, 0.93)},
                    ]
                }
            }
        },
        "styles": {
            "color": {"text": "#344054", "background": "#FFFFFF"},
            "typography": {"fontFamily": fonts["texte"], "fontSize": "1.0625rem", "lineHeight": "1.65"},
            "elements": {
                "heading": {"typography": {"fontFamily": fonts["titres"]}, "color": {"text": f"var(--wp--preset--color--{SOMBRE})"}},
                "h1": {"typography": {"fontSize": "clamp(2.4rem, 5.5vw, 3.8rem)", "fontWeight": "800", "lineHeight": "1.08", "letterSpacing": "-0.02em"}},
                "h2": {"typography": {"fontSize": "clamp(1.8rem, 3.6vw, 2.6rem)", "fontWeight": "800", "lineHeight": "1.15", "letterSpacing": "-0.01em"}},
                "h3": {"typography": {"fontSize": "1.25rem", "fontWeight": "700"}},
                "button": {
                    "border": {"radius": "999px"},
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
