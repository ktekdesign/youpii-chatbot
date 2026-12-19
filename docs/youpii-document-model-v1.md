# Youpii Document Model — version 1.0

## Purpose and boundaries

The Document Model is the editor's intermediate representation for one WordPress
page or post. It is separate from the existing \`SitePlan\`, which remains the
input to the current AI site-generation workflow.

The published WordPress document remains the source of truth. A Youpii document
is an editing representation and must carry enough WordPress revision metadata
to support optimistic concurrency. It is not an authorization token and does
not grant access to a WordPress post.

The canonical runtime contract is \`youpii.document.Document\`. Its JSON Schema
is available through \`document_json_schema()\`; generate and version the schema
from this model rather than maintaining a second, divergent hand-written schema.

## Envelope

- \`schema_version\`: exact contract version; v1 accepts only \`1.0\`.
- \`document_id\`: stable Youpii-side identifier.
- \`document_type\`: \`page\` or \`post\`.
- \`metadata\`: title, slug, publication status and excerpt.
- \`wordpress\`: optional post/revision/content-hash reference used for concurrency checks.
- \`nodes\`: ordered content tree.

A future incompatible contract must use a new schema version and an explicit
migration. Unknown versions fail validation; they are never silently coerced.

## Initial native component catalogue

| Node kind | Purpose | Editable properties |
| --- | --- | --- |
| \`hero\` | Main page introduction | title, subtitle, image URL/alt, alignment |
| \`text\` | Paragraph, heading or quote | plain text, style, optional heading level |
| \`image\` | Image and caption | URL, alt text, caption |
| \`button\` | Explicit user-clicked link | label, href, appearance |
| \`container\` | Layout grouping | stack/row/columns, gap, child nodes |
| \`gutenberg\` | Native or third-party Gutenberg block | opaque WordPress block payload |

The catalogue is intentionally small. Existing generated sections in
\`youpii.plan\` are not automatically equivalent to these editor components;
mapping them belongs to a later, separately tested adapter.

## Gutenberg preservation contract

A \`gutenberg\` node stores the WordPress \`parse_blocks()\` representation:
\`blockName\`, \`attrs\`, \`innerBlocks\`, \`innerHTML\` and \`innerContent\`.
Unknown fields are also retained.

The payload is opaque. Youpii must not normalize, regenerate, sanitize into a
different structure, or discard it merely because the editor has no visual
component for it. The adapter must preserve order and nested blocks. Unsupported
blocks are shown as read-only/opaque in the editor until a compatible editing
component exists.

Opaque Gutenberg payloads are imported content, not trusted AI instructions.
AI-generated edits may target only validated native component fields. They must
not rewrite opaque block payloads or introduce arbitrary HTML, JavaScript,
shortcodes or executable attributes.

## Validation and limits

- Unknown top-level and native component fields are rejected.
- Unknown Gutenberg block fields are retained.
- Node identifiers are unique across the complete document tree.
- Maximum 500 document nodes and nesting depth 32.
- Gutenberg \`innerHTML\` is limited to 1,000,000 characters per block.
- Slugs use lowercase ASCII letters, digits and single hyphens.
- Link schemes are limited to HTTP, HTTPS, mailto and tel; protocol-relative URLs
  and executable schemes are rejected.
- These checks validate document shape, not URL safety, media ownership,
  authorization, HTML safety or publication permission. Those are adapter/API
  responsibilities.

## Concurrency contract

Before writing a document to WordPress, the future adapter must re-read the
current post and compare its latest revision/content hash with the WordPress
reference captured at import time. If the source changed, the write must stop
and surface a conflict. A later conflict-resolution flow may offer reload,
compare or an explicit user-authorized overwrite; it must never silently win.

WordPress revisions remain enabled and are the recovery mechanism for published
content. The editor must not create a second, independent publication history.

## Explicitly out of scope for Phase 1

- Gutenberg import/export implementation.
- WordPress REST API writes.
- Visual canvas, drag-and-drop and responsive preview.
- AI editing.
- Automatic conflict resolution or publication.

Phase 1 delivers only the validated contract and its automated tests.
