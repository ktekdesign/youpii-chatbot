"""Versioned intermediate document model for the Youpii visual editor.

This model is deliberately separate from SitePlan: SitePlan remains the AI
site-generation input, while Document is the editor's representation of one
WordPress page or post. Unknown/native Gutenberg blocks are opaque payloads and
must be preserved by adapters rather than interpreted or rewritten by the AI.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal, Union
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DOCUMENT_SCHEMA_VERSION = "1.0"
MAX_DOCUMENT_NODES = 500
MAX_DOCUMENT_DEPTH = 32
MAX_GUTENBERG_HTML_LENGTH = 1_000_000
MAX_DOCUMENT_SERIALIZED_BYTES = 5_000_000
NODE_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$")
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class DocumentMetadata(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=1, max_length=200)
    status: Literal["draft", "publish", "private", "pending", "future"] = "draft"
    excerpt: str = Field(default="", max_length=5000)

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        if not SLUG.fullmatch(value):
            raise ValueError("slug must contain lowercase letters, digits and single hyphens")
        return value


class WordPressReference(StrictModel):
    """Optimistic-concurrency metadata; it is not an authorization credential."""

    post_id: int = Field(gt=0)
    modified_gmt: datetime | None = None
    revision_id: int | None = Field(default=None, gt=0)
    content_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class HeroProps(StrictModel):
    title: str = Field(min_length=1, max_length=300)
    subtitle: str = Field(default="", max_length=2000)
    image_url: str = Field(default="", max_length=2048)
    image_alt: str = Field(default="", max_length=500)
    alignment: Literal["left", "center", "right"] = "left"


class TextProps(StrictModel):
    text: str = Field(min_length=1, max_length=20000)
    style: Literal["paragraph", "heading", "quote"] = "paragraph"
    level: int | None = Field(default=None, ge=1, le=6)


class ImageProps(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    alt: str = Field(default="", max_length=500)
    caption: str = Field(default="", max_length=2000)


class ButtonProps(StrictModel):
    label: str = Field(min_length=1, max_length=120)
    href: str = Field(min_length=1, max_length=2048)
    appearance: Literal["primary", "secondary", "outline"] = "primary"

    @field_validator("href")
    @classmethod
    def validate_href(cls, value: str) -> str:
        value = value.strip()
        parsed = urlsplit(value)
        if parsed.scheme and parsed.scheme not in {"https", "http", "mailto", "tel"}:
            raise ValueError("unsupported link scheme")
        if parsed.scheme in {"http", "https"} and not parsed.netloc:
            raise ValueError("absolute HTTP links must include a host")
        if not parsed.scheme and (value.startswith("//") or value.startswith("\\\\")):
            raise ValueError("protocol-relative links are not allowed")
        return value


class ContainerProps(StrictModel):
    layout: Literal["stack", "row", "columns"] = "stack"
    gap: int = Field(default=16, ge=0, le=256)


class NodeBase(StrictModel):
    id: str

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not NODE_ID.fullmatch(value):
            raise ValueError("node id contains unsupported characters or is too long")
        return value


class HeroNode(NodeBase):
    kind: Literal["hero"] = "hero"
    props: HeroProps


class TextNode(NodeBase):
    kind: Literal["text"] = "text"
    props: TextProps


class ImageNode(NodeBase):
    kind: Literal["image"] = "image"
    props: ImageProps


class ButtonNode(NodeBase):
    kind: Literal["button"] = "button"
    props: ButtonProps


class GutenbergRawBlock(BaseModel):
    """Opaque WordPress parse_blocks() shape; extra keys are intentionally retained."""

    model_config = ConfigDict(extra="allow", validate_assignment=True)

    blockName: str | None = None
    attrs: dict = Field(default_factory=dict)
    innerBlocks: list["GutenbergRawBlock"] = Field(default_factory=list)
    innerHTML: str = Field(default="", max_length=MAX_GUTENBERG_HTML_LENGTH)
    innerContent: list[str | None] = Field(default_factory=list)


class GutenbergNode(NodeBase):
    kind: Literal["gutenberg"] = "gutenberg"
    raw: GutenbergRawBlock
    preservation: Literal["opaque"] = "opaque"


class ContainerNode(NodeBase):
    kind: Literal["container"] = "container"
    props: ContainerProps = Field(default_factory=ContainerProps)
    children: list["DocumentNode"] = Field(default_factory=list)


DocumentNode = Annotated[
    Union[HeroNode, TextNode, ImageNode, ButtonNode, ContainerNode, GutenbergNode],
    Field(discriminator="kind"),
]
ContainerNode.model_rebuild()
GutenbergRawBlock.model_rebuild()


class Document(StrictModel):
    """A single editable WordPress document, independent of Gutenberg serialization."""

    schema_version: Literal["1.0"] = DOCUMENT_SCHEMA_VERSION
    document_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._:-]+$")
    document_type: Literal["page", "post"] = "page"
    metadata: DocumentMetadata
    wordpress: WordPressReference | None = None
    nodes: list[DocumentNode] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_tree(self) -> "Document":
        seen: set[str] = set()
        count = 0

        def visit(node: DocumentNode, depth: int) -> None:
            nonlocal count
            count += 1
            if count > MAX_DOCUMENT_NODES:
                raise ValueError(f"document exceeds {MAX_DOCUMENT_NODES} nodes")
            if depth > MAX_DOCUMENT_DEPTH:
                raise ValueError(f"document exceeds maximum nesting depth {MAX_DOCUMENT_DEPTH}")
            if node.id in seen:
                raise ValueError(f"duplicate node id: {node.id}")
            seen.add(node.id)
            if isinstance(node, ContainerNode):
                for child in node.children:
                    visit(child, depth + 1)
            elif isinstance(node, GutenbergNode):
                # GutenbergNode represents the root block. Count it once,
                # then walk only its innerBlocks (avoids double-counting).
                _walk_raw_children(node.raw, depth + 1)

        def _walk_raw_children(block: GutenbergRawBlock, depth: int) -> None:
            nonlocal count
            for child in block.innerBlocks:
                count += 1
                if count > MAX_DOCUMENT_NODES:
                    raise ValueError(f"document exceeds {MAX_DOCUMENT_NODES} nodes")
                if depth > MAX_DOCUMENT_DEPTH:
                    raise ValueError(f"document exceeds maximum nesting depth {MAX_DOCUMENT_DEPTH}")
                _walk_raw_children(child, depth + 1)

        for item in self.nodes:
            visit(item, 1)
        if len(self.model_dump_json().encode("utf-8")) > MAX_DOCUMENT_SERIALIZED_BYTES:
            raise ValueError(f"document exceeds {MAX_DOCUMENT_SERIALIZED_BYTES} serialized bytes")
        return self


def document_json_schema() -> dict:
    """Return the canonical JSON Schema generated from the validated model."""
    return Document.model_json_schema()


def validate_document(payload: dict) -> Document:
    """Validate untrusted editor/API input before any persistence operation."""
    return Document.model_validate(payload)


def export_document(document: Document) -> dict:
    """Serialize without normalizing opaque Gutenberg payloads."""
    return document.model_dump(mode="json", by_alias=True)
