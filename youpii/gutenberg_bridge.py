"""Read-only bridge between WordPress Gutenberg blocks and Youpii Document nodes.

Blocks remain fully opaque. This module never interprets, rewrites, or sanitizes
block content. It only wraps top-level blocks as GutenbergNode payloads and
extracts them again for serialization preview.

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

# Limits must stay identical to the PHP adapter constants.
MAX_BLOCKS = MAX_DOCUMENT_NODES
MAX_DEPTH = MAX_DOCUMENT_DEPTH
MAX_BYTES = MAX_DOCUMENT_SERIALIZED_BYTES
MAX_HTML = MAX_GUTENBERG_HTML_LENGTH


def _walk_blocks(blocks: list[Any], depth: int = 1, count: list[int] | None = None) -> None:
    """Validate structure and limits without mutating. Raises ValueError on violation."""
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
        if len(html) > MAX_HTML:
            raise ValueError(f"innerHTML exceeds {MAX_HTML}")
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
    """
    _walk_blocks(blocks)
    nodes: list[GutenbergNode] = []
    for idx, block in enumerate(blocks):
        # Deep copy to guarantee no shared mutable state.
        raw_payload = copy.deepcopy(block)
        raw = GutenbergRawBlock.model_validate(raw_payload)
        nodes.append(
            GutenbergNode(
                id=f"gb-{idx}",
                raw=raw,
            )
        )
    return nodes


def export_nodes_to_blocks(nodes: list[GutenbergNode]) -> list[dict[str, Any]]:
    """Extract the original opaque block payloads. No rewriting."""
    blocks: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, GutenbergNode):
            raise TypeError("only GutenbergNode may be exported in this bridge")
        # model_dump keeps extra fields.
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
    """
    nodes = import_blocks_to_nodes(blocks)
    wp_ref = WordPressReference(
        post_id=post_id,
        revision_id=revision_id,
        content_sha256=content_sha256,
    )
    # modified_gmt parsing is left to the caller if needed; we store as-is via model.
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
    # Force full validation including size.
    validate_document(doc.model_dump(mode="json"))
    return doc


def content_fingerprint(blocks: list[dict[str, Any]]) -> str:
    """Stable SHA-256 of the JSON-normalized block list (sorted keys)."""
    canonical = json.dumps(blocks, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def assert_no_side_effects(original_blocks: list[dict[str, Any]]) -> None:
    """Utility used by tests: import then export must be identical and input untouched."""
    snapshot = copy.deepcopy(original_blocks)
    nodes = import_blocks_to_nodes(original_blocks)
    exported = export_nodes_to_blocks(nodes)
    if exported != snapshot:
        raise AssertionError("round-trip mutated blocks")
    if original_blocks != snapshot:
        raise AssertionError("input was mutated")
