import copy

import pytest
from pydantic import ValidationError

from youpii.document import (
    DOCUMENT_SCHEMA_VERSION,
    Document,
    document_json_schema,
    export_document,
    validate_document,
)


def sample_document():
    return {
        "schema_version": "1.0",
        "document_id": "page-home",
        "document_type": "page",
        "metadata": {
            "title": "Accueil",
            "slug": "accueil",
            "status": "draft",
        },
        "wordpress": {
            "post_id": 42,
            "revision_id": 7,
            "content_sha256": "a" * 64,
        },
        "nodes": [
            {
                "kind": "hero",
                "id": "hero-1",
                "props": {
                    "title": "Construisez votre avenir",
                    "subtitle": "Une expérience adaptée.",
                    "alignment": "center",
                },
            },
            {
                "kind": "gutenberg",
                "id": "plugin-block-1",
                "preservation": "opaque",
                "raw": {
                    "blockName": "vendor/interactive-map",
                    "attrs": {"mapId": 17, "settings": {"zoom": 8}},
                    "innerBlocks": [],
                    "innerHTML": '<div data-map="17">Map</div>',
                    "innerContent": ['<div data-map="17">Map</div>'],
                    "vendorMetadata": {"version": 3, "keep": True},
                },
            },
        ],
    }


def test_valid_document_and_schema_version():
    document = validate_document(sample_document())
    assert document.schema_version == DOCUMENT_SCHEMA_VERSION
    assert document.metadata.slug == "accueil"
    schema = document_json_schema()
    assert schema["properties"]["schema_version"]["const"] == "1.0"


def test_unknown_gutenberg_block_round_trips_without_loss():
    payload = sample_document()
    document = validate_document(payload)
    exported = export_document(document)
    assert exported["nodes"][1]["raw"] == payload["nodes"][1]["raw"]


def test_nested_gutenberg_blocks_round_trip():
    payload = sample_document()
    payload["nodes"][1]["raw"]["innerBlocks"] = [
        {
            "blockName": "vendor/map-marker",
            "attrs": {"label": "Centre"},
            "innerBlocks": [],
            "innerHTML": "<span>Centre</span>",
            "innerContent": ["<span>Centre</span>"],
        }
    ]
    document = validate_document(payload)
    assert export_document(document)["nodes"][1]["raw"]["innerBlocks"] == payload["nodes"][1]["raw"]["innerBlocks"]


def test_unknown_schema_version_is_rejected():
    payload = sample_document()
    payload["schema_version"] = "2.0"
    with pytest.raises(ValidationError):
        validate_document(payload)


@pytest.mark.parametrize("slug", ["Accueil", "../accueil", "a//b", "a b", "-accueil"])
def test_invalid_slug_is_rejected(slug):
    payload = sample_document()
    payload["metadata"]["slug"] = slug
    with pytest.raises(ValidationError):
        validate_document(payload)


def test_duplicate_node_ids_are_rejected_across_nested_nodes():
    payload = sample_document()
    payload["nodes"].append(
        {
            "kind": "container",
            "id": "container-1",
            "children": [
                {
                    "kind": "text",
                    "id": "hero-1",
                    "props": {"text": "Duplicate", "style": "paragraph"},
                }
            ],
        }
    )
    with pytest.raises(ValidationError, match="duplicate node id"):
        validate_document(payload)


def test_invalid_button_scheme_is_rejected():
    payload = sample_document()
    payload["nodes"].append(
        {
            "kind": "button",
            "id": "button-1",
            "props": {"label": "Run", "href": "javascript:alert(1)"},
        }
    )
    with pytest.raises(ValidationError):
        validate_document(payload)


def test_document_rejects_unknown_component_fields():
    payload = sample_document()
    payload["nodes"][0]["props"]["onClick"] = "alert(1)"
    with pytest.raises(ValidationError):
        validate_document(payload)


def test_export_does_not_mutate_input():
    payload = sample_document()
    original = copy.deepcopy(payload)
    export_document(validate_document(payload))
    assert payload == original



def test_document_node_count_limit_is_enforced():
    payload = sample_document()
    payload["nodes"] = [
        {
            "kind": "text",
            "id": f"text-{index}",
            "props": {"text": "content", "style": "paragraph"},
        }
        for index in range(501)
    ]
    with pytest.raises(ValidationError, match="exceeds 500 nodes"):
        validate_document(payload)


def test_document_nesting_depth_limit_is_enforced():
    payload = sample_document()
    child = {
        "kind": "text",
        "id": "leaf",
        "props": {"text": "content", "style": "paragraph"},
    }
    for index in reversed(range(33)):
        child = {
            "kind": "container",
            "id": f"container-{index}",
            "children": [child],
        }
    payload["nodes"] = [child]
    with pytest.raises(ValidationError, match="maximum nesting depth 32"):
        validate_document(payload)


def test_gutenberg_inner_html_limit_is_enforced():
    payload = sample_document()
    payload["nodes"][1]["raw"]["innerHTML"] = "x" * 1_000_001
    with pytest.raises(ValidationError):
        validate_document(payload)



def test_gutenberg_inner_block_depth_limit_is_enforced():
    payload = sample_document()
    raw = {
        "blockName": "vendor/leaf",
        "attrs": {},
        "innerBlocks": [],
        "innerHTML": "",
        "innerContent": [],
    }
    for index in reversed(range(32)):
        raw = {
            "blockName": f"vendor/container-{index}",
            "attrs": {},
            "innerBlocks": [raw],
            "innerHTML": "",
            "innerContent": [None],
        }
    payload["nodes"][1]["raw"] = raw
    with pytest.raises(ValidationError, match="maximum nesting depth 32"):
        validate_document(payload)


def test_gutenberg_inner_blocks_count_toward_document_limit():
    payload = sample_document()
    payload["nodes"][1]["raw"]["innerBlocks"] = [
        {
            "blockName": f"vendor/block-{index}",
            "attrs": {},
            "innerBlocks": [],
            "innerHTML": "",
            "innerContent": [],
        }
        for index in range(501)
    ]
    with pytest.raises(ValidationError, match="exceeds 500 nodes"):
        validate_document(payload)


def test_total_serialized_document_size_is_limited():
    payload = sample_document()
    payload["nodes"][1]["raw"]["attrs"] = {"payload": "x" * 5_000_001}
    with pytest.raises(ValidationError, match="serialized bytes"):
        validate_document(payload)
