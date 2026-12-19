<?php
/**
 * Exact 5_000_000 / 5_000_001 boundary and hook audit (read-only).
 *
 * Shared fixture: tests/fixtures/common_blocks.json
 * Both PHP and Python must produce the same UTF-8 byte length for that fixture
 * when using the explicit flags:
 *   json_encode($data, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)
 *
 * Boundary policy (identical on both sides):
 *   - strlen(json) <= 5000000 → accepted
 *   - strlen(json) >= 5000001 → rejected
 *
 * Hook audit (separate):
 * 1. Gutenberg adapter hooks: only rest_api_init → Youpii_Gutenberg_Adapter::register_routes()
 *    Routes: GET /youpii/v1/documents/(?P<id>\d+)
 *            POST /youpii/v1/documents/(?P<id>\d+)/serialize-preview
 * 2. Global plugin hooks (from class-youpii-admin.php): admin_menu, admin_enqueue_scripts,
 *    admin_post_*, admin_bar_menu. None of these write Gutenberg content.
 *
 * No write or publish path is registered by this adapter.
 */
