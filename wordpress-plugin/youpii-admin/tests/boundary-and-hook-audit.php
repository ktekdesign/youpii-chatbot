<?php
/**
 * Exact 5_000_000 / 5_000_001 boundary and hook audit (read-only).
 *
 * Shared fixture: tests/fixtures/common_blocks.json
 * Both PHP and Python must produce the same UTF-8 byte length (165) for that fixture
 * when using the explicit flags:
 *   json_encode($data, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)
 *
 * Boundary policy (identical on both sides, tested unconditionally):
 *   - strlen(json) == 5000000 → accepted
 *   - strlen(json) == 5000001 → rejected
 *
 * Hook audit (isolated):
 *
 * 1. Gutenberg adapter hooks (read-only only):
 *    - rest_api_init → Youpii_Gutenberg_Adapter::register_routes()
 *    Routes: GET  /youpii/v1/documents/(?P<id>\d+)
 *            POST /youpii/v1/documents/(?P<id>\d+)/serialize-preview
 *    No write/publish path.
 *
 * 2. Global plugin hooks (class-youpii-admin.php):
 *    - admin_menu, admin_enqueue_scripts, admin_bar_menu
 *    - admin_post_youpii_save_settings
 *    - admin_post_youpii_restore_revision   ← isolated: this is a WordPress revision
 *      restore action. It does not touch the Gutenberg adapter and does not
 *      write through the read-only bridge. It is a separate, capability-gated
 *      admin-post handler that already existed in the merged PR #4.
 *
 * The Gutenberg bridge itself registers no write or publish route.
 */
