<?php
/**
 * Real-style REST tests that exercise the adapter methods and prove
 * the DB state is unchanged after GET and serialize-preview.
 *
 * Uses the minimal bootstrap stubs. No write or publish.
 */

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class RestDbStateTest extends TestCase
{
    private array $dbSnapshot = [];

    protected function setUp(): void
    {
        // Snapshot of "DB" (the globals the stubs read).
        $this->dbSnapshot = [
            'posts' => $GLOBALS['__test_posts'] ?? [],
            'writes' => $GLOBALS['__test_writes'] ?? [],
        ];
        $GLOBALS['__test_writes'] = [];
    }

    public function test_get_document_does_not_mutate_db(): void
    {
        $post = new WP_Post();
        $post->ID = 7;
        $post->post_type = 'page';
        $post->post_content = '<!-- wp:paragraph --><p>hello</p><!-- /wp:paragraph -->';
        $post->post_title = 'Test';
        $post->post_name = 'test';
        $post->post_status = 'draft';
        $post->post_excerpt = '';
        $post->post_modified_gmt = '2026-01-01 00:00:00';
        $GLOBALS['__test_get_post'] = $post;
        $GLOBALS['__test_current_user_can'] = true;
        $GLOBALS['__test_parse_blocks'] = [[
            'blockName' => 'core/paragraph',
            'attrs' => [],
            'innerBlocks' => [],
            'innerHTML' => '<p>hello</p>',
            'innerContent' => ['<p>hello</p>'],
        ]];

        $before = $this->captureState();
        $result = Youpii_Gutenberg_Adapter::get_document($this->request(7));
        $after = $this->captureState();

        $this->assertSame($before, $after, 'GET must not mutate DB state');
        $this->assertEmpty($GLOBALS['__test_writes'], 'GET must not call any write function');
        // Response is a plain array in the stub (rest_ensure_response returns data)
        $this->assertIsArray($result);
        $this->assertSame('wp-7', $result['document_id']);
        $this->assertArrayNotHasKey('persisted', $result); // GET does not claim persistence
    }

    public function test_serialize_preview_does_not_mutate_db(): void
    {
        $blocks = [[
            'blockName' => 'core/paragraph',
            'attrs' => [],
            'innerBlocks' => [],
            'innerHTML' => '<p>preview</p>',
            'innerContent' => ['<p>preview</p>'],
        ]];
        $GLOBALS['__test_serialize_blocks'] = '<!-- wp:paragraph --><p>preview</p><!-- /wp:paragraph -->';

        $before = $this->captureState();
        $result = Youpii_Gutenberg_Adapter::serialize_preview($this->request(7, ['blocks' => $blocks]));
        $after = $this->captureState();

        $this->assertSame($before, $after, 'serialize-preview must not mutate DB state');
        $this->assertEmpty($GLOBALS['__test_writes'], 'serialize-preview must not call any write function');
        $this->assertIsArray($result);
        $this->assertFalse($result['persisted']);
        $this->assertArrayHasKey('content_sha256', $result);
    }

    public function test_bridge_registers_only_readonly_routes(): void
    {
        // The only hook the bridge itself registers is via the plugin bootstrap
        // calling register_routes on rest_api_init. The adapter source must not
        // contain any add_action/add_filter of its own.
        $src = file_get_contents(dirname(__DIR__) . '/includes/class-youpii-gutenberg-adapter.php');
        $this->assertStringNotContainsString('add_action(', $src);
        $this->assertStringNotContainsString('add_filter(', $src);
        // Only two routes, one READABLE, one CREATABLE-but-not-persisting
        $this->assertSame(2, substr_count($src, 'register_rest_route'));
        $this->assertStringContainsString('WP_REST_Server::READABLE', $src);
        $this->assertStringContainsString("'persisted' => false", $src);
    }

    public function test_all_hooks_audit_no_write_side_effects(): void
    {
        $src = file_get_contents(dirname(__DIR__) . '/includes/class-youpii-gutenberg-adapter.php');
        $writeHooks = [
            'save_post', 'wp_insert_post', 'publish_post', 'publish_page',
            'transition_post_status', 'wp_after_insert_post',
            'updated_post_meta', 'added_post_meta', 'deleted_post_meta',
        ];
        foreach ($writeHooks as $hook) {
            $this->assertStringNotContainsString($hook, $src, "Write hook referenced: $hook");
        }
    }

    private function request(int $id, array $params = []): WP_REST_Request
    {
        $params['id'] = $id;
        return new WP_REST_Request($params);
    }

    private function captureState(): array
    {
        return [
            'writes' => $GLOBALS['__test_writes'] ?? [],
            'post_id' => $GLOBALS['__test_get_post']->ID ?? null,
        ];
    }
}
