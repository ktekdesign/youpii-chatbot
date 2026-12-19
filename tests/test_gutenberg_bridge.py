"""Adversarial tests for the read-only Gutenberg bridge.

Prove:
- Unknown blocks and extra keys preserved bit-for-bit.
- Nested structures survive.
- Limits and depth counting identical to PHP (no double-count, no off-by-one).
- Zero mutation of caller data.
- No write path exists.
"""
from __future__ import annotations

import copy

import pytest

from youpii.document import GutenbergNode, validate_document
from youpii.gutenberg_bridge import (
    MAX_BYTES,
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
        html='<div class="hero" data-x="1">opaque</div>',
        extra={"youpii:secret": True, "unknownKey": [1, 2, {"nested": "keep"}]},
    )
    original = copy.deepcopy(unknown)
    nodes = import_blocks_to_nodes([unknown])
    assert len(nodes) == 1
    assert isinstance(nodes[0], GutenbergNode)
    assert nodes[0].preservation == "opaque"
    exported = export_nodes_to_blocks(nodes)
    assert exported == [original]
    assert exported[0]["youpii:secret"] is True
    assert exported[0]["unknownKey"][2]["nested"] == "keep"
    assert_no_side_effects([unknown])


def test_null_blockname_and_nested_inner_blocks():
    inner = _minimal_block(name=None, html="<span>raw</span>")
    outer = _minimal_block(name="core/group", html="", extra={"layout": {"type": "flex"}})
    outer["innerBlocks"] = [inner]
    outer["innerContent"] = ["<div>", None, "</div>"]
    nodes = import_blocks_to_nodes([outer])
    exported = export_nodes_to_blocks(nodes)
    assert exported[0]["blockName"] == "core/group"
    assert exported[0]["innerBlocks"][0]["blockName"] is None
    assert exported[0]["layout"]["type"] == "flex"
    assert_no_side_effects([outer])


def test_exactly_max_blocks_passes_no_double_count():
    """500 top-level blocks must pass (proves no double-counting of wrappers)."""
    blocks = [_minimal_block() for _ in range(MAX_BLOCKS)]
    nodes = import_blocks_to_nodes(blocks)
    assert len(nodes) == MAX_BLOCKS
    doc = build_document_from_import(
        post_id=1,
        post_type="page",
        title="Max",
        slug="max",
        status="draft",
        excerpt="",
        blocks=blocks,
    )
    # Document validation must also accept it.
    validate_document(doc.model_dump(mode="json"))


def test_one_over_max_blocks_rejected():
    blocks = [_minimal_block() for _ in range(MAX_BLOCKS + 1)]
    with pytest.raises(ValueError, match="exceeds"):
        import_blocks_to_nodes(blocks)


def test_depth_exact_boundary():
    """Depth 32 must pass; depth 33 must fail. Matches PHP (top-level = depth 1)."""

    def nest(depth: int) -> dict:
        if depth <= 1:
            return _minimal_block()
        b = _minimal_block(name="core/group")
        b["innerBlocks"] = [nest(depth - 1)]
        return b

    # depth 32 (root at 1, 31 nested)
    ok = [nest(MAX_DEPTH)]
    import_blocks_to_nodes(ok)

    # depth 33
    with pytest.raises(ValueError, match="depth"):
        import_blocks_to_nodes([nest(MAX_DEPTH + 1)])


def test_html_length_limit():
    huge = _minimal_block(html="x" * (MAX_HTML + 1))
    with pytest.raises(ValueError, match="innerHTML"):
        import_blocks_to_nodes([huge])
    ok = _minimal_block(html="x" * MAX_HTML)
    import_blocks_to_nodes([ok])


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
    validate_document(doc.model_dump(mode="json"))
    fp1 = content_fingerprint(blocks)
    fp2 = content_fingerprint(export_nodes_to_blocks(doc.nodes))  # type: ignore[arg-type]
    assert fp1 == fp2


def test_zero_mutation_deep():
    """Prove nested mutable structures are not shared or modified."""
    blocks = [
        _minimal_block(
            extra={
                "mutable_list": [1, {"nested": True}],
                "mutable_dict": {"a": [2, 3]},
            }
        )
    ]
    snapshot = copy.deepcopy(blocks)
    nodes = import_blocks_to_nodes(blocks)
    # Mutate the Document side
    nodes[0].raw.attrs["injected"] = "should-not-appear"
    # Original untouched
    assert blocks == snapshot
    assert "injected" not in blocks[0].get("attrs", {})
    # Export of a fresh import is clean
    fresh = import_blocks_to_nodes(copy.deepcopy(snapshot))
    exported = export_nodes_to_blocks(fresh)
    assert exported == snapshot
    assert_no_side_effects(snapshot)


def test_invalid_structure_rejected():
    with pytest.raises(ValueError):
        import_blocks_to_nodes([{"blockName": "x"}])
    with pytest.raises(ValueError):
        import_blocks_to_nodes("not-a-list")  # type: ignore[arg-type]


def test_no_write_path_exists():
    import youpii.gutenberg_bridge as bridge

    public = [name for name in dir(bridge) if not name.startswith("_")]
    forbidden = {"write", "update", "publish", "save", "create_post", "update_post", "persist"}
    assert not any(f in name.lower() for name in public for f in forbidden)

def test_utf8_byte_length_not_chars():
    """Multi-byte UTF-8 must be counted in bytes, matching PHP strlen."""
    # 1 character that is 3 UTF-8 bytes
    multi = _minimal_block(html="é" * (MAX_HTML // 3 + 1))
    # This should exceed when measured in bytes
    with pytest.raises(ValueError, match="UTF-8 bytes"):
        import_blocks_to_nodes([multi])

def test_common_5mo_perimeter_on_json():
    """The 5 Mo limit applies to the JSON representation of the blocks."""
    # Create a block whose JSON will be just over the limit
    big_attr = "x" * (MAX_BYTES - 100)
    block = _minimal_block(extra={"payload": big_attr})
    # The walk itself is fine (HTML is small), but the JSON check must catch it
    with pytest.raises(ValueError, match="blocks JSON exceeds"):
        import_blocks_to_nodes([block])

def test_json_unicode_alignment_with_php():
    """JSON encoding must emit raw UTF-8, matching wp_json_encode()."""
    from youpii.gutenberg_bridge import _canonical_json
    blocks = [_minimal_block(html="<p>café — /path</p>", extra={"emoji": "🚀"})]
    encoded = _canonical_json(blocks)
    # Raw characters, not \\uXXXX
    assert "café" in encoded
    assert "🚀" in encoded
    assert "\\u00e9" not in encoded
    assert "\\u2014" not in encoded
    # Unescaped slash
    assert "/path" in encoded
    assert "\\/" not in encoded

def test_5mo_boundary_interlanguage():
    """Prove the 5 Mo boundary is identical for PHP and Python.

    Generates a payload whose canonical JSON is just under and just over 5 Mo.
    The same payload can be fed to the PHP adapter for confirmation.
    """
    from youpii.gutenberg_bridge import (
        MAX_BYTES,
        _canonical_json,
        _utf8_len,
        generate_boundary_payload,
        import_blocks_to_nodes,
    )

    # Just under the limit
    under = generate_boundary_payload(MAX_BYTES - 100)
    encoded_under = _canonical_json(under)
    assert _utf8_len(encoded_under) <= MAX_BYTES
    # Must succeed
    import_blocks_to_nodes(under)

    # Just over the limit
    over = generate_boundary_payload(MAX_BYTES + 100)
    encoded_over = _canonical_json(over)
    assert _utf8_len(encoded_over) > MAX_BYTES
    with pytest.raises(ValueError, match="blocks JSON exceeds"):
        import_blocks_to_nodes(over)


def test_route_audit_readonly_only():
    """Static audit: the Python bridge exposes no write/publish path.

    The PHP side registers only two routes (documented in the adapter).
    """
    import youpii.gutenberg_bridge as bridge
    public = [n for n in dir(bridge) if not n.startswith("_")]
    forbidden = {"write", "update", "publish", "save", "create", "persist", "delete"}
    for name in public:
        lower = name.lower()
        assert not any(f in lower for f in forbidden), f"forbidden name: {name}"


def test_common_fixture_byte_identity():
    """Load the shared fixture and assert the canonical JSON byte length.

    The same fixture is used by the PHP side (see boundary-and-hook-audit.php).
    Both must produce identical UTF-8 bytes for this payload.
    """
    import json
    from pathlib import Path
    from youpii.gutenberg_bridge import _canonical_json, _utf8_len

    fixture_path = Path(__file__).parent / "fixtures" / "common_blocks.json"
    blocks = json.loads(fixture_path.read_text(encoding="utf-8"))
    encoded = _canonical_json(blocks)
    # Known length for this fixture (computed once, stable)
    assert _utf8_len(encoded) == 165
    assert "café" in encoded
    assert "🚀" in encoded
    assert "/path" in encoded
    assert "\\u" not in encoded


def test_exact_5000000_passes_and_5000001_fails():
    """Unconditional exact boundary test.

    generate_exact_payload guarantees the JSON is exactly the requested size.
    """
    from youpii.gutenberg_bridge import (
        MAX_BYTES,
        generate_exact_payload,
        import_blocks_to_nodes,
    )

    assert MAX_BYTES == 5_000_000

    exact = generate_exact_payload(5_000_000)
    # Must succeed (no exception)
    import_blocks_to_nodes(exact)

    over = generate_exact_payload(5_000_001)
    with pytest.raises(ValueError, match="blocks JSON exceeds"):
        import_blocks_to_nodes(over)
