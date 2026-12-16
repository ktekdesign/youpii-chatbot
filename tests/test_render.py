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


def test_button_on_secondary_background_uses_main_color(plan):
    home = render_site(plan)["accueil"]
    assert '<!-- wp:button {"backgroundColor":"youpii-principal","textColor":"youpii-clair"} -->' in home
