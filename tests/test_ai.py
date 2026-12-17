"""Tests de l'orchestration sans appel réseau : un faux client imite l'API Claude."""

from types import SimpleNamespace as NS

import pytest

from youpii import ai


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
    with pytest.raises(ai.YoupiiError, match="Reformulez"):
        ai.generate_plan(brief, client=client)


def test_edit_sends_current_plan_and_request(plan):
    edited = plan.model_copy(deep=True)
    edited.style.couleur_principale = "#1F7A4D"
    client = FakeClient(beta_responses=[text_response(edited.model_dump_json())])
    result = ai.edit_plan(plan, "Mets du vert", client=client)
    assert result.style.couleur_principale == "#1F7A4D"
    prompt = client.beta.messages.calls[0]["messages"][0]["content"]
    assert "Mets du vert" in prompt and plan.nom in prompt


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


def test_reference_site_is_analyzed_and_guides_generation(brief, plan):
    brief.site_reference = "www.exemple-agence.bj"
    client = FakeClient(
        responses=[text_response("- ambiance : moderne\n- en-tête : sombre\n- coins : arrondis")],
        beta_responses=[text_response(plan.model_dump_json())],
    )
    ai.generate_plan(brief, client=client)
    analyse = client.messages.calls[0]
    assert analyse["tools"][0]["type"] == "web_fetch_20260318"
    assert "https://www.exemple-agence.bj" in analyse["messages"][0]["content"]
    prompt = client.beta.messages.calls[0]["messages"][0]["content"]
    assert "Inspiration visuelle" in prompt and "en-tête : sombre" in prompt


def test_unreachable_reference_site_is_ignored(brief, plan):
    brief.site_reference = "https://introuvable.test"
    client = FakeClient(responses=[text_response("INDISPONIBLE")], beta_responses=[text_response(plan.model_dump_json())])
    ai.generate_plan(brief, client=client)
    assert "Inspiration visuelle" not in client.beta.messages.calls[0]["messages"][0]["content"]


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
    answer = interview.messages[-2]["content"][0]  # avant la réponse de Youpii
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
