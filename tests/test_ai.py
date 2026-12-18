"""Tests de l'orchestration sans appel réseau : un faux client imite l'API Claude."""

from types import SimpleNamespace as NS

import pytest

from youpii import ai, config


def usage():
    return NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0)


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, responses=(), beta_responses=()):
        self.messages = FakeMessages(responses)
        self.beta = NS(messages=FakeMessages(beta_responses))


def text_response(text, stop="end_turn"):
    return NS(content=[NS(type="text", text=text)], stop_reason=stop, usage=usage())


def test_interview_asks_then_returns_brief(brief):
    tool_call = NS(type="tool_use", name="terminer_entretien", id="tu_1", input=brief.model_dump())
    client = FakeClient(
        responses=[
            text_response("Bonjour ! Comment s'appelle votre structure ?"),
            NS(content=[NS(type="text", text="Merci !"), tool_call], stop_reason="tool_use", usage=usage()),
        ]
    )
    interview = ai.Interview(client=client)

    first = interview.send("Bonjour")
    assert first.brief is None and "structure" in first.reply

    second = interview.send("Association Lumière des Enfants, Cotonou...")
    assert second.brief == brief
    # Le résultat d'outil est ajouté pour que la conversation reste valide.
    assert interview.messages[-1]["content"][0]["type"] == "tool_result"
    assert client.messages.calls[0]["model"] == "claude-haiku-5-5"


def test_generate_plan_sends_schema_in_prompt_and_fallback(brief, plan):
    client = FakeClient(beta_responses=[text_response(plan.model_dump_json())])
    result = ai.generate_plan(brief, client=client)
    assert result == plan
    call = client.beta.messages.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["fallbacks"] == "default"
    # Pas de sortie structurée stricte : le schéma est trop gros pour l'API.
    assert "format" not in call["output_config"]
    assert '"accroche"' in call["system"][0]["text"]


def test_generate_plan_accepts_json_in_code_block(brief, plan):
    wrapped = "Voici le plan :\n```json\n" + plan.model_dump_json() + "\n```"
    client = FakeClient(beta_responses=[text_response(wrapped)])
    assert ai.generate_plan(brief, client=client) == plan


def test_generate_plan_retries_once_on_business_rule_error(brief, plan, plan_dict):
    plan_dict["pages"][0]["slug"] = "home"  # schéma respecté, règle métier violée
    import json

    client = FakeClient(
        beta_responses=[text_response(json.dumps(plan_dict)), text_response(plan.model_dump_json())]
    )
    assert ai.generate_plan(brief, client=client) == plan
    retry_messages = client.beta.messages.calls[1]["messages"]
    assert "corrige" in retry_messages[-1]["content"]


def test_interview_rejects_bad_phone_then_accepts(brief):
    bad = brief.model_dump()
    bad["coordonnees"]["telephone"] = "41997527702"
    bad["coordonnees"]["whatsapp"] = "41997527702"
    good = brief.model_dump()
    client = FakeClient(
        responses=[
            NS(content=[NS(type="tool_use", name="terminer_entretien", id="tu_1", input=bad)],
               stop_reason="tool_use", usage=usage()),
            text_response("Ce numéro ne semble pas béninois. Pouvez-vous le donner avec l'indicatif ?"),
            NS(content=[NS(type="tool_use", name="terminer_entretien", id="tu_2", input=good)],
               stop_reason="tool_use", usage=usage()),
        ]
    )
    interview = ai.Interview(client=client)
    first = interview.send("41997527702, oui pour WhatsApp")
    assert first.brief is None and "indicatif" in first.reply
    error = interview.messages[2]["content"][0]
    assert error["is_error"] is True and "béninois" in error["content"]

    second = interview.send("+229 01 00 00 00 00")
    assert second.brief.coordonnees.telephone == "+229 01 00 00 00 00"


def test_check_brief_requires_a_contact(brief):
    data = brief.model_dump()
    data["coordonnees"] = {"telephone": "", "whatsapp": "", "email": "", "adresse": ""}
    result, problems = ai.check_brief(data)
    assert result is None and any("moyen de contact" in p for p in problems)


def test_check_brief_rejects_bad_email(brief):
    data = brief.model_dump()
    data["coordonnees"]["email"] = "contact@exemple"
    _, problems = ai.check_brief(data)
    assert any("e-mail" in p for p in problems)


def test_refusal_becomes_friendly_error(brief):
    client = FakeClient(beta_responses=[text_response("", stop="refusal")])
    with pytest.raises(ai.YoupiError, match="Reformulez"):
        ai.generate_plan(brief, client=client)


def test_edit_returns_only_changes(plan):
    import json

    ops = {"operations": [
        {"op": "replace", "path": "/style/couleur_principale", "value": "#1F7A4D"},
        {"op": "remove", "path": "/pages/0/sections/1"},
        {"op": "replace", "path": "/slogan", "value": "Nouveau slogan"},
    ]}
    client = FakeClient(beta_responses=[text_response(json.dumps(ops))])
    result = ai.edit_plan(plan, "Mets du vert", client=client)
    assert result.style.couleur_principale == "#1F7A4D" and result.slogan == "Nouveau slogan"
    assert len(result.pages[0].sections) == len(plan.pages[0].sections) - 1
    assert plan.style.couleur_principale != "#1F7A4D"  # l'original n'est pas modifié
    call = client.beta.messages.calls[0]
    assert "Mets du vert" in call["messages"][0]["content"] and plan.nom in call["messages"][0]["content"]
    assert call["max_tokens"] <= 8000 and call["output_config"]["effort"] == "low"
    assert len(client.beta.messages.calls) == 1


def test_edit_falls_back_to_full_plan_when_changes_do_not_apply(plan):
    import json

    edited = plan.model_copy(deep=True)
    edited.style.couleur_principale = "#1F7A4D"
    bad = {"operations": [{"op": "replace", "path": "/pages/9/titre", "value": "x"}]}
    client = FakeClient(beta_responses=[text_response(json.dumps(bad)), text_response(edited.model_dump_json())])
    result = ai.edit_plan(plan, "Mets du vert", client=client)
    assert result.style.couleur_principale == "#1F7A4D" and len(client.beta.messages.calls) == 2


def test_apply_operations_add_at_end_and_invalid_ops():
    data = {"a": [1, 2], "b": {"c": 1}}
    assert ai.apply_operations(data, [{"op": "add", "path": "/a/-", "value": 3}])["a"] == [1, 2, 3]
    assert ai.apply_operations(data, [{"op": "add", "path": "/a/0", "value": 0}])["a"] == [0, 1, 2]
    assert data == {"a": [1, 2], "b": {"c": 1}}
    with pytest.raises(ValueError):
        ai.apply_operations(data, [{"op": "move", "path": "/a"}])
    with pytest.raises(ValueError):
        ai.apply_operations(data, [{"op": "replace", "path": "/b/zz", "value": 1}])


def test_interview_caches_the_conversation():
    client = FakeClient(responses=[text_response("Bonjour !")])
    ai.Interview(client=client).send("Bonjour")
    assert client.messages.calls[0]["cache_control"] == {"type": "ephemeral"}


def test_donations_removed_for_a_company():
    from youpii.ai import remove_off_topic
    from youpii.plan import Brief, SitePlan

    from pathlib import Path

    EXAMPLES = Path(__file__).resolve().parent.parent / "exemples"
    plan = SitePlan.model_validate_json((EXAMPLES / "plan_agence.json").read_text(encoding="utf-8"))
    brief = Brief.model_validate_json((EXAMPLES / "brief_agence.json").read_text(encoding="utf-8"))
    plan.pages[0].sections[-1].bouton.cible = "page"
    plan.pages[0].sections[-1].bouton.valeur = "faire-un-don"
    out = remove_off_topic(plan, brief)
    assert [p.slug for p in out.pages] == ["accueil", "nos-services", "contact"]
    assert all(s.type != "don" for p in out.pages for s in p.sections)
    assert out.pages[0].sections[-1].bouton.valeur == "contact"


def test_donations_kept_for_an_ngo(brief, plan):
    from youpii.ai import remove_off_topic

    assert "faire-un-don" in [p.slug for p in remove_off_topic(plan, brief).pages]


DESIGN = {
    "couleur_principale": "#C2410C", "couleur_secondaire": "#FACC15", "couleur_fonce": "#1C1917",
    "ambiance": "classique", "entete": "clair", "coins": "droits", "police_titres": "Playfair Display",
    "police_texte": "Lato", "accroche": "partage", "cartes": "bordure", "boutons": "plein",
    "titres": "majuscules", "notes": "Site sobre et lumineux, beaucoup de blanc.",
}


def test_reference_site_is_analyzed_and_applied(brief, plan, monkeypatch):
    import json

    from youpii import reference

    facts = reference.ReferenceFacts(url="https://www.exemple-agence.bj", colors=["#C2410C"],
                                     google_fonts=["Playfair Display"], screenshots=[b"jpeg1", b"jpeg2"])
    monkeypatch.setattr(reference, "fetch", lambda url: facts)
    brief.site_reference = "www.exemple-agence.bj"
    brief.couleurs_souhaitees = ""
    client = FakeClient(responses=[text_response(json.dumps(DESIGN))],
                        beta_responses=[text_response(plan.model_dump_json())])
    result = ai.generate_plan(brief, client=client)

    analyse = client.messages.calls[0]
    blocks = analyse["messages"][0]["content"]
    assert [b["type"] for b in blocks] == ["image", "image", "text"]
    assert "#C2410C" in blocks[-1]["text"] and "Playfair Display" in blocks[-1]["text"]
    assert analyse["output_config"]["format"]["type"] == "json_schema"
    prompt = client.beta.messages.calls[0]["messages"][0]["content"]
    assert "Inspiration visuelle" in prompt and "accroche : partage" in prompt
    # Le style du site aimé est appliqué tel quel, couleurs comprises.
    st = result.style
    assert (st.accroche, st.police_titres, st.cartes, st.couleur_principale, st.couleur_fonce) == (
        "partage", "Playfair Display", "bordure", "#C2410C", "#1C1917")


def test_client_colors_win_over_reference(brief, plan, monkeypatch):
    import json

    from youpii import reference

    monkeypatch.setattr(reference, "fetch", lambda url: reference.ReferenceFacts(url=url, colors=["#C2410C"]))
    brief.site_reference = "exemple.bj"
    brief.couleurs_souhaitees = "vert et jaune"
    client = FakeClient(responses=[text_response(json.dumps(DESIGN))],
                        beta_responses=[text_response(plan.model_dump_json())])
    st = ai.generate_plan(brief, client=client).style
    assert st.couleur_principale == plan.style.couleur_principale and st.police_titres == "Playfair Display"


def test_unreachable_reference_site_is_ignored(brief, plan, monkeypatch):
    from youpii import reference

    monkeypatch.setattr(reference, "fetch", lambda url: None)
    brief.site_reference = "https://introuvable.test"
    client = FakeClient(responses=[text_response("INDISPONIBLE")], beta_responses=[text_response(plan.model_dump_json())])
    result = ai.generate_plan(brief, client=client)
    assert client.messages.calls[0]["tools"][0]["type"] == "web_fetch_20260318"  # repli
    assert "Inspiration visuelle" not in client.beta.messages.calls[0]["messages"][0]["content"]
    assert result.style == plan.style


def test_reference_measures_from_html_and_css():
    from youpii.reference import extract

    html = """<html><head><title>Agence Lumière</title><meta name="theme-color" content="#0a7">
    <link href="https://fonts.googleapis.com/css2?family=Montserrat:wght@400;700&amp;family=Open+Sans&display=swap" rel="stylesheet">
    </head><body><a style="background:#E11D48">x</a></body></html>"""
    css = [":root{--brand-primary:#E11D48;--accent-color:#FBBF24}.btn{background:#E11D48;border-radius:4px}"
           "h1{font-family:'Montserrat',sans-serif;text-transform:uppercase}nav{text-transform:uppercase}"
           ".x{text-transform:uppercase;color:rgb(251,191,36)}header{background:#111827}.card{border-radius:2px}"]
    facts = extract("https://x.bj", html, css)
    assert facts.title == "Agence Lumière" and facts.theme_color == "#00AA77"
    assert facts.google_fonts == ["Montserrat", "Open Sans"]
    assert facts.colors[0] == "#E11D48" and "#FBBF24" in facts.colors
    assert "#111827" in facts.dark_colors
    assert facts.named_colors["--brand-primary"] == "#E11D48"
    assert facts.radius == "droits" and facts.uppercase_titles
    assert "Montserrat" in facts.summary()


def test_interview_asks_for_a_reference_site():
    assert "site web que le client aime" in ai.INTERVIEW_SYSTEM


def test_interview_choice_question_and_answer():
    ask = NS(type="tool_use", name="proposer_choix", id="tu_c",
             input={"question": "Quelles pages voulez-vous ?", "options": ["Accueil", "Services", "Contact"],
                    "multiple": True, "autre": True})
    client = FakeClient(responses=[
        NS(content=[NS(type="text", text="Merci !"), ask], stop_reason="tool_use", usage=usage()),
        text_response("Très bien. Quelle est votre adresse e-mail ?"),
    ])
    interview = ai.Interview(client=client)
    turn = interview.send("Bonjour")
    assert turn.choix.multiple and turn.choix.options == ["Accueil", "Services", "Contact"]
    assert turn.reply == "Merci !\n\nQuelles pages voulez-vous ?"
    assert [t["name"] for t in client.messages.calls[0]["tools"]] == ["terminer_entretien", "proposer_choix"]

    # La réponse du client devient le résultat de l'outil (conversation valide pour l'API)
    interview.send("Accueil, Contact")
    answer = interview.messages[-2]["content"][0]  # avant la réponse de Youpi
    assert answer == {"type": "tool_result", "tool_use_id": "tu_c", "content": "Accueil, Contact"}
    assert interview.pending_choice == ""


def test_choice_numbers_typed_in_terminal():
    c = ai.Choice("Pages ?", ["Accueil", "Services", "Contact"], multiple=True)
    assert c.answer("1,3") == "Accueil, Contact"
    assert c.answer("Une page blog") == "Une page blog"
    assert ai.Choice("WhatsApp ?", ["Oui", "Non"]).answer("2 ") == "Non"


def test_bad_choice_is_sent_back_to_the_model():
    ask = NS(type="tool_use", name="proposer_choix", id="tu_c",
             input={"question": "Couleur ?", "options": ["Bleu"], "multiple": False, "autre": True})
    client = FakeClient(responses=[
        NS(content=[ask], stop_reason="tool_use", usage=usage()),
        text_response("Quelles couleurs aimez-vous ?"),
    ])
    interview = ai.Interview(client=client)
    turn = interview.send("Bonjour")
    assert turn.choix is None and "couleurs" in turn.reply
    assert interview.messages[-2]["content"][0]["is_error"] is True
    assert interview.pending_choice == ""


def test_choose_photo_sends_numbered_images():
    client = FakeClient(responses=[text_response('{"choix": 2, "nouvelle_recherche": ""}')])
    number, query = ai.choose_photo([b"\x89PNGxxxx", b"\xff\xd8jpeg"], "Activité : boulangerie", client=client)
    assert (number, query) == (2, "")
    content = client.messages.calls[0]["messages"][0]["content"]
    assert [c["text"] for c in content if c["type"] == "text"][:2] == ["Photo 1", "Photo 2"]
    images = [c for c in content if c["type"] == "image"]
    assert images[0]["source"]["media_type"] == "image/png" and images[1]["source"]["media_type"] == "image/jpeg"
    assert client.messages.calls[0]["model"] == ai.config.PHOTO_MODEL


def test_choose_photo_can_reject_all_and_survives_errors():
    client = FakeClient(responses=[text_response('{"choix": 0, "nouvelle_recherche": "bakery bread africa"}')])
    assert ai.choose_photo([b"a"], "x", client=client) == (0, "bakery bread africa")
    client = FakeClient(responses=[text_response("pas du json")])
    assert ai.choose_photo([b"a"], "x", client=client) == (1, "")
    client = FakeClient(responses=[text_response('{"choix": 9, "nouvelle_recherche": ""}')])
    assert ai.choose_photo([b"a", b"b"], "x", client=client) == (1, "")


def test_choice_drops_other_options_and_repeated_question():
    ask = NS(type="tool_use", name="proposer_choix", id="tu_c",
             input={"question": "Dans quel pays ?", "options": ["Bénin", "Togo", "Autre pays", "Autre"],
                    "multiple": False, "autre": False})
    client = FakeClient(responses=[
        NS(content=[NS(type="text", text="Merci ! Dans quel pays êtes-vous ?"), ask], stop_reason="tool_use", usage=usage()),
    ])
    turn = ai.Interview(client=client).send("Cotonou")
    assert turn.choix.options == ["Bénin", "Togo"] and turn.choix.autre
    assert turn.reply == "Merci ! Dans quel pays êtes-vous ?"


def test_interview_prompt_has_recap_and_progress():
    assert "Récapitulatif" in ai.INTERVIEW_SYSTEM and "(3/13)" in ai.INTERVIEW_SYSTEM
    assert "bleu et jaune" in ai.INTERVIEW_SYSTEM


def test_classify_request():
    client = FakeClient(responses=[text_response('{"intention": "prix", "reponse": "Gratuit 12 mois."}')])
    intent = ai.classify_request("combien ?", "OFFRE", client=client)
    assert intent.intention == "prix" and intent.reponse == "Gratuit 12 mois."
    assert client.messages.calls[0]["model"] == config.INTERVIEW_MODEL
    bad = FakeClient(responses=[text_response("pas du json")])
    assert ai.classify_request("x", "", client=bad).intention == "modification"


def test_generate_plan_copies_client_pixels_never_the_model_s(brief, plan):
    from youpii.plan import Suivi
    invented = plan.model_copy(deep=True)
    invented.suivi = Suivi(meta_pixel="999999999999999")  # le modèle invente un pixel
    brief.suivi = Suivi(tiktok_pixel="C9ABCDEF0123456789AB")
    client = FakeClient(beta_responses=[text_response(invented.model_dump_json())])
    result = ai.generate_plan(brief, client=client)
    assert result.suivi.tiktok_pixel == "C9ABCDEF0123456789AB" and result.suivi.meta_pixel == ""


def test_pixel_ids_are_validated():
    import pytest
    from pydantic import ValidationError

    from youpii.plan import Suivi
    s = Suivi(meta_pixel="1234 5678 9012 345", google_ads="123456789", google_tag_manager="gtm-ab12cd")
    assert (s.meta_pixel, s.google_ads, s.google_tag_manager) == ("123456789012345", "AW-123456789", "GTM-AB12CD")
    for field, value in [("google_analytics", "UA-12345-1"), ("tiktok_pixel", "<script>"), ("meta_pixel", "12ab")]:
        with pytest.raises(ValidationError):
            Suivi(**{field: value})
    assert not Suivi().actif() and s.actif()
