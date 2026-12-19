"""Read-only bridge between WordPress Gutenberg blocks and Youpii Document nodes.

Blocks remain fully opaque. This module never interprets, rewrites, or sanitizes
block content. It only wraps top-level blocks as GutenbergNode payloads and
extracts them again for serialization preview.

Limits and counting are identical to the PHP adapter (UTF-8 byte lengths):
- MAX_BLOCKS = 500 (each block counted once)
- MAX_DEPTH = 32 (top-level list is depth 1)
- MAX_BYTES = 5_000_000 (UTF-8 byte length of JSON blocks *and* of the Document)
- MAX_HTML = 1_000_000 (UTF-8 byte length of each innerHTML)

JSON Unicode alignment (strict):
- PHP: wp_json_encode() = json_encode(..., JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)
- Python: json.dumps(..., ensure_ascii=False, separators=(",", ":"))
- Both emit raw UTF-8, unescaped slashes, compact form.
- Size checks use this exact encoding. Fingerprints use sorted keys for stability.

No write, update, or publish operations exist here.
"""
from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from .document import (
    MAX_DOCUMENT_DEPTH,
    MAX_DOCUMENT_NODES,
    MAX_DOCUMENT_SERIALIZED_BYTES,
    MAX_GUTENBERG_HTML_LENGTH,
    Document,
    DocumentMetadata,
    GutenbergNode,
    GutenbergRawBlock,
    WordPressReference,
    validate_document,
)

# Strict alignment with PHP adapter constants.
MAX_BLOCKS = MAX_DOCUMENT_NODES          # 500
MAX_DEPTH = MAX_DOCUMENT_DEPTH           # 32
MAX_BYTES = MAX_DOCUMENT_SERIALIZED_BYTES  # 5_000_000
MAX_HTML = MAX_GUTENBERG_HTML_LENGTH     # 1_000_000


def _utf8_len(s: str) -> int:
    """UTF-8 byte length — matches PHP strlen() on UTF-8 strings."""
    return len(s.encode("utf-8"))


def _canonical_json(obj: Any) -> str:
    """JSON encoding that matches wp_json_encode() defaults.

    - Raw UTF-8 characters (no \\uXXXX)
    - Unescaped slashes
    - Compact separators
    """
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _walk_blocks(blocks: list[Any], depth: int = 1, count: list[int] | None = None) -> None:
    """Exact match of the PHP adapter walk.

    - Top-level list is depth 1.
    - Every block (including nested) is counted once.
    - Depth is checked before descending.
    - Size checks use UTF-8 byte length (matches PHP strlen).
    - Raises ValueError on any violation. Does not mutate.
    """
    if count is None:
        count = [0]
    if not isinstance(blocks, list):
        raise ValueError("blocks must be a list")
    for block in blocks:
        count[0] += 1
        if count[0] > MAX_BLOCKS:
            raise ValueError(f"exceeds {MAX_BLOCKS} blocks")
        if depth > MAX_DEPTH:
            raise ValueError(f"exceeds depth {MAX_DEPTH}")
        if not isinstance(block, dict):
            raise ValueError("block must be an object")
        required = {"blockName", "attrs", "innerBlocks", "innerHTML", "innerContent"}
        if not required.issubset(block.keys()):
            raise ValueError("block missing required keys")
        if block.get("blockName") is not None and not isinstance(block["blockName"], str):
            raise ValueError("blockName must be string or null")
        if not isinstance(block.get("attrs"), dict):
            raise ValueError("attrs must be object")
        if not isinstance(block.get("innerBlocks"), list):
            raise ValueError("innerBlocks must be list")
        html = block.get("innerHTML", "")
        if not isinstance(html, str):
            raise ValueError("innerHTML must be string")
        if _utf8_len(html) > MAX_HTML:
            raise ValueError(f"innerHTML exceeds {MAX_HTML} UTF-8 bytes")
        if not isinstance(block.get("innerContent"), list):
            raise ValueError("innerContent must be list")
        for frag in block["innerContent"]:
            if frag is not None and not isinstance(frag, str):
                raise ValueError("innerContent fragments must be string or null")
        _walk_blocks(block["innerBlocks"], depth + 1, count)


def import_blocks_to_nodes(blocks: list[dict[str, Any]]) -> list[GutenbergNode]:
    """Wrap each top-level block as an opaque GutenbergNode.

    The raw payload is deep-copied so the caller cannot mutate the Document.
    Extra keys on blocks are preserved by GutenbergRawBlock (extra=allow).
    Counting and depth match the PHP adapter exactly (no double-count).
    """
    _walk_blocks(blocks)
    # Common 5 Mo perimeter on the JSON representation of the blocks
    # (same encoding as PHP wp_json_encode).
    encoded = _canonical_json(blocks)
    if _utf8_len(encoded) > MAX_BYTES:
        raise ValueError(f"blocks JSON exceeds {MAX_BYTES} UTF-8 bytes")
    nodes: list[GutenbergNode] = []
    for idx, block in enumerate(blocks):
        raw_payload = copy.deepcopy(block)
        raw = GutenbergRawBlock.model_validate(raw_payload)
        nodes.append(GutenbergNode(id=f"gb-{idx}", raw=raw))
    return nodes


def export_nodes_to_blocks(nodes: list[GutenbergNode]) -> list[dict[str, Any]]:
    """Extract the original opaque block payloads. No rewriting."""
    blocks: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, GutenbergNode):
            raise TypeError("only GutenbergNode may be exported in this bridge")
        dumped = node.raw.model_dump(mode="json", by_alias=True)
        blocks.append(dumped)
    return blocks


def build_document_from_import(
    post_id: int,
    post_type: str,
    title: str,
    slug: str,
    status: str,
    excerpt: str,
    blocks: list[dict[str, Any]],
    modified_gmt: str | None = None,
    revision_id: int | None = None,
    content_sha256: str | None = None,
) -> Document:
    """Construct a validated Document from a WordPress import response.

    This is the read-only path. It does not call WordPress.
    content_sha256 is the SHA-256 of the original post_content (HTML), matching PHP.
    """
    nodes = import_blocks_to_nodes(blocks)
    wp_ref = WordPressReference(
        post_id=post_id,
        revision_id=revision_id,
        content_sha256=content_sha256,
    )
    doc = Document(
        document_id=f"wp-{post_id}",
        document_type=post_type if post_type in {"page", "post"} else "page",
        metadata=DocumentMetadata(
            title=title or "Untitled",
            slug=slug or f"post-{post_id}",
            status=status if status in {"draft", "publish", "private", "pending", "future"} else "draft",
            excerpt=excerpt or "",
        ),
        wordpress=wp_ref,
        nodes=nodes,
    )
    # Also enforce the common 5 Mo limit on the Document JSON itself.
    doc_json = doc.model_dump_json()
    if _utf8_len(doc_json) > MAX_BYTES:
        raise ValueError(f"document JSON exceeds {MAX_BYTES} UTF-8 bytes")
    validate_document(doc.model_dump(mode="json"))
    return doc


def content_fingerprint(blocks: list[dict[str, Any]]) -> str:
    """Stable SHA-256 of the canonical JSON block list (sorted keys, no spaces).

    This is distinct from the PHP content_sha256 which hashes the serialized HTML.
    Use this only for block-structure identity checks.
    Encoding matches the common Unicode rules (raw UTF-8).
    """
    canonical = json.dumps(blocks, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def assert_no_side_effects(original_blocks: list[dict[str, Any]]) -> None:
    """Prove import then export is identical and the caller's data is untouched."""
    snapshot = copy.deepcopy(original_blocks)
    nodes = import_blocks_to_nodes(original_blocks)
    exported = export_nodes_to_blocks(nodes)
    if exported != snapshot:
        raise AssertionError("round-trip mutated blocks")
    if original_blocks != snapshot:
        raise AssertionError("input was mutated")


# ---------------------------------------------------------------------------
# Inter-language boundary proof helpers (used by tests)
# ---------------------------------------------------------------------------

def generate_boundary_payload(target_bytes: int) -> list[dict[str, Any]]:
    """Generate a minimal block list whose canonical JSON is close to target_bytes.

    Used by tests to prove the 5 Mo boundary is identical in PHP and Python.
    """
    # Base structure overhead
    base = _minimal_block_for_test()
    base_json = _canonical_json([base])
    overhead = _utf8_len(base_json)
    # Fill the remaining with a single string attribute
    remaining = max(0, target_bytes - overhead - 20)  # small margin
    base["attrs"]["payload"] = "x" * remaining
    return [base]


def _minimal_block_for_test() -> dict[str, Any]:
    return {
        "blockName": "core/paragraph",
        "attrs": {},
        "innerBlocks": [],
        "innerHTML": "<p></p>",
        "innerContent": ["<p></p>"],
    }
