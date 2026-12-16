import anthropic
import pytest
from pydantic import ValidationError

from youpii.plan import SECTION_TYPES, SitePlan


def test_example_plan_is_valid(plan):
    assert [p.slug for p in plan.pages] == ["accueil", "nos-programmes", "faire-un-don", "contact"]


def test_home_page_must_come_first(plan_dict):
    plan_dict["pages"].reverse()
    with pytest.raises(ValidationError, match="accueil"):
        SitePlan.model_validate(plan_dict)


def test_bad_slug_rejected(plan_dict):
    plan_dict["pages"][1]["slug"] = "Nos Programmes"
    with pytest.raises(ValidationError, match="slug"):
        SitePlan.model_validate(plan_dict)


def test_duplicate_slugs_rejected(plan_dict):
    plan_dict["pages"][2]["slug"] = "contact"
    with pytest.raises(ValidationError, match="même slug"):
        SitePlan.model_validate(plan_dict)


def test_bad_color_rejected(plan_dict):
    plan_dict["style"]["couleur_principale"] = "orange"
    with pytest.raises(ValidationError, match="couleur"):
        SitePlan.model_validate(plan_dict)


def test_unknown_section_rejected(plan_dict):
    plan_dict["pages"][0]["sections"].append({"type": "carrousel", "titre": "x"})
    with pytest.raises(ValidationError):
        SitePlan.model_validate(plan_dict)


def test_schema_for_structured_output_lists_every_section():
    schema = anthropic.transform_schema(SitePlan)
    text = str(schema)
    for section_type in SECTION_TYPES:
        assert f"'{section_type}'" in text
