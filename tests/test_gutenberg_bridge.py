"""Adversarial tests for the read-only Gutenberg bridge.

These tests prove:
- Unknown blocks and extra keys are preserved bit-for-bit.
- Nested structures survive.
- Limits are enforced identically to the PHP adapter.
- No mutation of caller data (no side-effects).
- No write path exists.
"""
from __future__ import annotations

import copy
import json

import pytest

from youpii.document import GutenbergNode, validate_document
from youpii.gutenberg_bridge import (
    MAX_BLOCKS,
    MAX_DEPTH,
    MAX_HTML,
    assert_no_side_effects,
    build_document_from_import,
    content_fingerprint,
    export_nodes_to_blocks,
    import_blocks_to_nodes,
)


def _minimal_block(name: str = "core/paragraph", html: str = "<p>hello</p>", extra: dict | None = None) -> dict:
    block = {
        "blockName": name,
        "attrs": {"dropCap": False},
        "innerBlocks": [],
        "innerHTML": html,
        "innerContent": [html],
    }
    if extra:
        block.update(extra)
    return block


def test_roundtrip_preserves_unknown_block_and_extra_keys():
    unknown = _minimal_block(
        name="vendor/custom-hero",
        html="<div class=\"hero\" data-x=\"1\">opaque</div>",
        extra={"youpii:secret": True, "unknownKey": [1, 2, {"nested": "keep"}]},
    )
    original = copy.deepcopy(unknown)
    nodes = import_blocks_to_nodes([unknown])
    assert len(nodes) == 1
    assert isinstance(nodes[0], GutenbergNode)
    assert nodes[0].preservation == "opaque"
    exported = export_nodes_to_blocks(nodes)
    assert exported == [original]
    # Extra key survived.
    assert exported[0]["youpii:secret"] is True
    assert exported[0]["unknownKey"][2]["nested"] == "keep"
    assert_no_side_effects([unknown])


def test_null_blockname_and_nested_inner_blocks():
    inner = _minimal_block(name=None, html="<span>raw</span>")
    outer = _minimal_block(
        name="core/group",
        html="",
        extra={"layout": {"type": "flex"}},
    )
    outer["innerBlocks"] = [inner]
    outer["innerContent"] = ["<div>", None, "</div>"]
    nodes = import_blocks_to_nodes([outer])
    exported = export_nodes_to_blocks(nodes)
    assert exported[0]["blockName"] == "core/group"
    assert exported[0]["innerBlocks"][0]["blockName"] is None
    assert exported[0]["layout"]["type"] == "flex"
    assert_no_side_effects([outer])


def test_limits_enforced():
    # Too many blocks
    many = [_minimal_block() for _ in range(MAX_BLOCKS + 1)]
    with pytest.raises(ValueError, match="exceeds"):
        import_blocks_to_nodes(many)

    # Too deep
    def nest(depth: int) -> dict:
        if depth <= 0:
            return _minimal_block()
        b = _minimal_block(name="core/group")
        b["innerBlocks"] = [nest(depth - 1)]
        return b

    with pytest.raises(ValueError, match="depth"):
        import_blocks_to_nodes([nest(MAX_DEPTH + 2)])

    # HTML too long
    huge = _minimal_block(html="x" * (MAX_HTML + 1))
    with pytest.raises(ValueError, match="innerHTML"):
        import_blocks_to_nodes([huge])


def test_build_document_validates_and_preserves():
    blocks = [
        _minimal_block(name="core/heading", html="<h2>Title</h2>", extra={"level": 2}),
        _minimal_block(name="third-party/block", html="<custom/>", extra={"foo": "bar"}),
    ]
    doc = build_document_from_import(
        post_id=42,
        post_type="page",
        title="Test Page",
        slug="test-page",
        status="draft",
        excerpt="ex",
        blocks=blocks,
        content_sha256="a" * 64,
    )
    assert doc.document_id == "wp-42"
    assert len(doc.nodes) == 2
    assert all(isinstance(n, GutenbergNode) for n in doc.nodes)
    # Re-validate
    validate_document(doc.model_dump(mode="json"))
    # Fingerprint stable
    fp1 = content_fingerprint(blocks)
    fp2 = content_fingerprint(export_nodes_to_blocks(doc.nodes))  # type: ignore[arg-type]
    assert fp1 == fp2


def test_no_mutation_of_caller_data():
    blocks = [_minimal_block(extra={"mutable": {"a": 1}})]
    original_id = id(blocks[0])
    original_mutable = id(blocks[0]["mutable"])
    import_blocks_to_nodes(blocks)
    assert id(blocks[0]) == original_id
    assert id(blocks[0]["mutable"]) == original_mutable
    assert blocks[0]["mutable"]["a"] == 1


def test_invalid_structure_rejected():
    with pytest.raises(ValueError):
        import_blocks_to_nodes([{"blockName": "x"}])  # missing keys
    with pytest.raises(ValueError):
        import_blocks_to_nodes("not-a-list")  # type: ignore[arg-type]


def test_serialize_preview_contract_has_no_write():
    """The Python bridge has no function that could write. This is a documentation test."""
    import youpii.gutenberg_bridge as bridge
    public = [name for name in dir(bridge) if not name.startswith("_")]
    forbidden = {"write", "update", "publish", "save", "create_post", "update_post"}
    assert not any(f in name.lower() for name in public for f in forbidden)
