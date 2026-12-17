import re

from youpii.plan import Bouton, Image
from youpii.render import PRINCIPAL, button_href, global_styles, image, render_site

BLOCK = re.compile(r"<!-- (/?)wp:([a-z-]+)(?: \{.*?\})?( /)? -->")


def assert_balanced(markup: str) -> None:
    stack = []
    for closing, name, selfclosing in BLOCK.findall(markup):
        if selfclosing:
            continue
        if closing:
            assert stack and stack[-1] == name, f"bloc {name} mal fermé"
            stack.pop()
        else:
            stack.append(name)
    assert not stack, f"blocs non fermés : {stack}"


def test_every_page_has_balanced_blocks(plan):
    pages = render_site(plan)
    assert set(pages) == {"accueil", "nos-programmes", "faire-un-don", "contact"}
    for markup in pages.values():
        assert markup
        assert_balanced(markup)


def test_text_is_escaped(plan):
    plan.pages[0].sections[0].titre = "Tom & <Jerry>"
    assert "Tom &amp; &lt;Jerry&gt;" in render_site(plan)["accueil"]


def test_apostrophes_kept_as_typed(plan):
    assert "réussir à l'école" in render_site(plan)["accueil"]


def test_missing_image_is_skipped():
    assert image(Image(url="", recherche="x", alt="y")) == ""


def test_image_attributes_escaped():
    out = image(Image(url="https://x.test/a.jpg", recherche="", alt='Le "grand" jour'))
    assert 'alt="Le &quot;grand&quot; jour"' in out


def test_button_links():
    assert button_href(Bouton(libelle="x", cible="whatsapp", valeur="+229 01 23 45 67 89")) == "https://wa.me/2290123456789"
    assert button_href(Bouton(libelle="x", cible="telephone", valeur="+229 01 23")) == "tel:+2290123"
    assert button_href(Bouton(libelle="x", cible="email", valeur=" a@b.bj ")) == "mailto:a@b.bj"
    assert button_href(Bouton(libelle="x", cible="page", valeur="contact")) == "/contact/"


def test_contact_page_has_whatsapp_button(plan):
    assert "https://wa.me/2290100000000" in render_site(plan)["contact"]


def test_global_styles_use_client_colors(plan):
    styles = global_styles(plan)
    palette = {c["slug"]: c["color"] for c in styles["settings"]["color"]["palette"]["custom"]}
    assert palette[PRINCIPAL] == "#1D4E89"


def test_cta_band_is_full_width_with_light_button(plan):
    home = render_site(plan)["accueil"]
    assert '<div class="wp-block-group yp-cta alignfull has-youpii-clair-color has-youpii-principal-background-color' in home
    assert '<div class="wp-block-button yp-btn-light">' in home


def test_hero_with_photo_is_dark_cover(plan):
    plan.pages[0].sections[0].image.url = "https://images.test/hero.jpg"
    home = render_site(plan)["accueil"]
    assert home.startswith("<!-- wp:cover ")
    assert '"className":"yp-hero"' in home.split("\n", 1)[0]
    assert 'src="https://images.test/hero.jpg"' in home


def test_hero_without_photo_is_dark_band(plan):
    assert '"className":"yp-hero yp-hero--plein"' in render_site(plan)["accueil"].split("\n", 1)[0]


def test_hero_secondary_button_and_highlights(plan):
    hero = plan.pages[0].sections[0]
    hero.bouton_secondaire = Bouton(libelle="Nos programmes", cible="page", valeur="nos-programmes")
    hero.atouts = ["Basé à Cotonou"]
    home = render_site(plan)["accueil"]
    assert '<div class="wp-block-button yp-btn-grad">' in home
    assert '<div class="wp-block-button is-style-outline"><a class="wp-block-button__link wp-element-button" href="/nos-programmes/">' in home
    assert '<ul class="wp-block-list yp-chips"><!-- wp:list-item -->\n<li>Basé à Cotonou</li>' in home


def test_service_cards_have_icons(plan):
    plan.pages[0].sections[1].elements[0].icone = "ecole"
    home = render_site(plan)["accueil"]
    card = re.search(r'<div class="wp-block-group yp-card yp-i-ecole" style="([^"]+)"', home)
    assert card and card.group(1).startswith("padding-top:var(--wp--preset--spacing--40)")


def test_inner_pages_start_with_banner(plan):
    page = render_site(plan)["contact"]
    assert '"className":"yp-banner"' in page.split("\n", 1)[0]
    assert '<a href="/">Accueil</a> › Contact' in page
    assert '"className":"yp-banner"' not in render_site(plan)["accueil"]


def test_header_and_footer_parts(plan):
    from youpii.render import render_footer, render_header

    header = render_header(plan)
    assert '<!-- wp:navigation {"className":"yp-wpnav"' in header and '"openSubmenusOnClick":false' in header
    assert '"label":"Accueil","url":"/"' in header
    assert '<li><a href="/">Accueil</a></li><li><a href="/nos-programmes/">' in render_header(plan, wp=False)
    assert 'href="https://wa.me/2290100000000"' in header
    assert_balanced(header)
    footer = render_footer(plan, 2026)
    assert "© 2026 Association Lumière des Enfants" in footer and "Lun-Ven : 15h-19h" in footer
    assert_balanced(footer)


def test_contact_page_has_form_posting_to_extension(plan):
    page = render_site(plan)["contact"]
    assert '<form class="yp-form" method="post" action="/?rest_route=/youpii/v1/contact">' in page
    assert '<input type="hidden" name="retour" value="/contact/">' in page
    assert_balanced(page)


def test_contact_form_can_be_turned_off(plan):
    plan.pages[-1].sections[0].formulaire = False
    assert "yp-form" not in render_site(plan)["contact"]


def test_site_whatsapp_number(plan):
    from youpii.render import site_whatsapp

    assert site_whatsapp(plan) == "2290100000000"


def test_steps_section_renders(plan):
    from youpii.plan import Element, Etapes

    plan.pages[0].sections.append(Etapes(type="etapes", titre="Comment ça marche", elements=[Element(titre="Contact", description="On en parle.")]))
    home = render_site(plan)["accueil"]
    assert '"className":"yp-steps"' in home and '"className":"yp-step"' in home
    assert_balanced(home)


def test_neutral_sections_alternate_backgrounds(plan):
    page = render_site(plan)["nos-programmes"]  # a_propos (blanc) puis faq (teinté)
    sections = re.findall(r'<div class="(wp-block-group alignfull[^"]*)"', page)  # le bandeau a sa propre classe
    assert "youpii-doux" not in sections[0] and "youpii-doux" in sections[1]


def test_tint_mixes_with_white():
    from youpii.render import tint

    assert tint("#000000") == "#E6E6E6"
    assert tint("#1D4E89", 0) == "#1D4E89"


def test_light_header_and_square_corners(plan):
    from youpii.render import render_footer, render_header

    plan.style.entete = "clair"
    plan.style.coins = "droits"
    assert '"className":"yp-header yp-header--clair"' in render_header(plan)
    assert "yp-footer--clair" in render_footer(plan, 2026)
    styles = global_styles(plan)
    assert "--yp-k:.25" in styles["styles"]["css"]
    assert styles["styles"]["elements"]["button"]["border"]["radius"] == "6px"


def test_old_brief_without_reference_still_loads(brief):
    assert brief.site_reference == ""


def test_fixed_site_texts_follow_site_language(plan):
    from youpii.render import render_footer, render_site

    plan.langue = "pt"
    pages = render_site(plan)
    joined = "\n".join(pages.values())
    assert "Envie-nos uma mensagem" in joined and "Enviar mensagem" in joined
    assert "Envoyer le message" not in joined
    footer = render_footer(plan, 2026)
    assert "Todos os direitos reservados." in footer and "Horário" in footer


def test_translate_step():
    from youpii.langues import langue, translate_step

    assert translate_step("en", "Site web a.b.com dans ISPConfig...") == "Website a.b.com on the server..."
    assert translate_step("pt", "Je publie vos pages...") == "A publicar as suas páginas..."
    assert translate_step("fr", "Je publie vos pages...") == "Je publie vos pages..."
    assert translate_step("en", "Étape inconnue") == "Étape inconnue"
    assert (langue("pt-BR"), langue("en_US"), langue(""), langue("de")) == ("pt-BR", "en", "fr", "fr")
    assert langue("pt-PT") == "pt" and translate_step("pt-BR", "Je publie vos pages...") == "Publicando suas páginas..."


def test_brazilian_portuguese_site(plan):
    from youpii.render import render_footer, render_site

    plan.langue = "pt-BR"
    joined = "\n".join(render_site(plan).values())
    assert "Envie uma mensagem" in joined and "Contato" in render_footer(plan, 2026)


def test_submenus_from_page_parent(plan):
    from youpii.render import render_header

    child = plan.pages[1]
    data = plan.model_dump()
    data["pages"][1]["parent"] = plan.pages[0].slug
    from youpii.plan import SitePlan

    plan = SitePlan.model_validate(data)
    assert plan.pages[1].parent == plan.pages[0].slug
    header = render_header(plan)
    assert "<!-- wp:navigation-submenu" in header and "<!-- /wp:navigation-submenu -->" in header
    assert f'"url":"/{child.slug}/"' in header
    static = render_header(plan, wp=False)
    assert '<li class="yp-has-sub"><a href="/">' in static and '<ul class="yp-sub">' in static
    assert 'class="yp-menu-sub"' in static
    assert_balanced(static)


def test_invalid_parent_is_dropped(plan):
    from youpii.plan import SitePlan

    data = plan.model_dump()
    data["pages"][1]["parent"] = "inconnue"
    data["pages"][0]["parent"] = data["pages"][1]["slug"]  # l'accueil n'est jamais une sous-page
    plan = SitePlan.model_validate(data)
    assert all(p.parent == "" for p in plan.pages)


def test_style_variants_css(plan):
    from youpii.render import render_header

    plan.style.separateurs = "biais"
    plan.style.rythme = "aere"
    plan.style.entete_disposition = "capsule"
    css = global_styles(plan)["styles"]["css"]
    assert "clip-path:polygon" in css and "--wp--preset--spacing--70:clamp(4.5rem" in css
    assert "yp-header--capsule" in render_header(plan)


def test_diversify_is_seeded_and_keeps_ai_choices(plan):
    from youpii.parcours import diversify

    styles = []
    for seed in ("site-a", "site-b", "site-c", "site-d", "site-e"):
        st = plan.style.model_copy(update={"accroche": "couleur"})
        diversify(st, seed)
        assert st.accroche == "couleur"  # choix explicite de l'IA gardé
        styles.append((st.entete_disposition, st.separateurs, st.rythme, st.cartes, st.boutons))
    assert len(set(styles)) > 1
    a, b = plan.style.model_copy(), plan.style.model_copy()
    diversify(a, "x"); diversify(b, "x")
    assert a == b


def test_news_section_is_a_paginated_query(plan):
    from youpii.plan import Actualites
    from youpii.render import render_actualites

    html = render_actualites(Actualites(type="actualites", titre="Actualités", nombre=6), lang="fr")
    assert '<!-- wp:query {"queryId":1,"query":{"perPage":6' in html and '"inherit":false' in html
    assert "wp:query-pagination-numbers" in html and "Lire la suite" in html and "yp-posts-grid" in html
    assert_balanced(html)
    teaser = render_actualites(Actualites(type="actualites", titre="Actualités", nombre=3, pagination=False), lang="en")
    assert "query-pagination" not in teaser and "Read more" in teaser


def test_blog_template_matches_theme_file():
    from youpii.preview import THEME_DIR
    from youpii.render import render_blog_template

    assert (THEME_DIR / "templates" / "index.html").read_text(encoding="utf-8").strip() == render_blog_template("fr").strip()
    assert '"inherit":true' in render_blog_template("pt") and "Seguinte" in render_blog_template("pt")


def test_list_style_and_seo_data(plan):
    from youpii.render import seo_data

    plan.style.articles = "liste"
    assert "grid-template-columns:1fr" in global_styles(plan)["styles"]["css"]
    plan.pages[0].description = "Soutien scolaire à Cotonou."
    data = seo_data(plan)
    assert data["name"] == plan.nom and data["description"] == "Soutien scolaire à Cotonou."
    assert data["type"] == "LocalBusiness" and data["telephone"]


def test_preview_shows_sample_posts(plan):
    from youpii.plan import Actualites
    from youpii.preview import preview_pages

    plan.pages[1].sections.append(Actualites(type="actualites", titre="Actualités", nombre=6))
    page = preview_pages(plan)[plan.pages[1].slug]
    assert page.count('class="wp-block-group yp-post"') == 3 and "page-numbers current" in page
    assert "Aucun article" not in page
