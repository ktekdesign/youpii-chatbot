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


def test_generate_plan_uses_structured_output_and_fallback(brief, plan):
    client = FakeClient(beta_responses=[text_response(plan.model_dump_json())])
    result = ai.generate_plan(brief, client=client)
    assert result == plan
    call = client.beta.messages.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["fallbacks"] == "default"
    assert call["output_config"]["format"]["type"] == "json_schema"


def test_generate_plan_retries_once_on_business_rule_error(brief, plan, plan_dict):
    plan_dict["pages"][0]["slug"] = "home"  # schéma respecté, règle métier violée
    import json

    client = FakeClient(
        beta_responses=[text_response(json.dumps(plan_dict)), text_response(plan.model_dump_json())]
    )
    assert ai.generate_plan(brief, client=client) == plan
    retry_messages = client.beta.messages.calls[1]["messages"]
    assert "corrige" in retry_messages[-1]["content"]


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
