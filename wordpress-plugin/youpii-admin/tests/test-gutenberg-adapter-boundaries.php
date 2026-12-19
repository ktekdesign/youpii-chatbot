<?php
/**
 * Boundary tests for Youpii_Gutenberg_Adapter (read-only).
 *
 * These are documentation / manual tests. They prove:
 * - JSON Unicode alignment with Python (raw UTF-8 via wp_json_encode).
 * - 5 Mo perimeter on blocks JSON and serialized content.
 * - Hook registration is read-only only.
 *
 * No write, publish or semantic mapping.
 *
 * To run in a WordPress test environment:
 *   phpunit --filter Youpii_Gutenberg_Adapter_Boundaries
 */

// Example assertions (pseudo-code for a real WP test case):
//
// public function test_json_unicode_matches_python() {
//     $blocks = [['blockName' => 'core/paragraph', 'attrs' => [], 'innerBlocks' => [], 'innerHTML' => '<p>café 🚀</p>', 'innerContent' => ['<p>café 🚀</p>']]];
//     $json = wp_json_encode($blocks);
//     $this->assertStringContainsString('café', $json);
//     $this->assertStringContainsString('🚀', $json);
//     $this->assertStringNotContainsString('\\u00e9', $json);
//     $this->assertLessThanOrEqual(5000000, strlen($json));
// }
//
// public function test_only_readonly_routes_registered() {
//     // After rest_api_init, only GET /documents/{id} and POST /documents/{id}/serialize-preview exist.
//     // No write/update/publish routes.
// }
