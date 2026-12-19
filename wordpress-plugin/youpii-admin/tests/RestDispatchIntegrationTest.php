<?php
/**
 * Integration-style tests using WordPressHarness.
 *
 * - Registers routes via the adapter
 * - Dispatches GET and serialize-preview
 * - Snapshots the in-memory DB before and after
 * - Asserts no write functions were called and no write hooks fired
 *
 * No write or publish.
 */

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class RestDispatchIntegrationTest extends TestCase
{
    protected function setUp(): void
    {
        unset($GLOBALS['__test_get_post']);
        WordPressHarness::reset();
        // Seed one page
        WordPressHarness::insertPost([
            'post_type' => 'page',
            'post_title' => 'Home',
            'post_name' => 'home',
            'post_content' => '<!-- wp:paragraph --><p>hi</p><!-- /wp:paragraph -->',
            'post_status' => 'draft',
        ]);
        $GLOBALS['__test_current_user_can'] = true;
        $GLOBALS['__test_parse_blocks'] = [[
            'blockName' => 'core/paragraph',
            'attrs' => [],
            'innerBlocks' => [],
            'innerHTML' => '<p>hi</p>',
            'innerContent' => ['<p>hi</p>'],
        ]];
        $GLOBALS['__test_serialize_blocks'] = '<!-- wp:paragraph --><p>hi</p><!-- /wp:paragraph -->';
    }

    public function test_dispatch_get_does_not_mutate_db_or_fire_write_hooks(): void
    {
        Youpii_Gutenberg_Adapter::register_routes();
        $this->assertCount(2, WordPressHarness::$routes);

        $before = WordPressHarness::snapshot();
        $request = new WP_REST_Request(['id' => 1]);
        $perm = Youpii_Gutenberg_Adapter::can_edit_document($request);
        $this->assertTrue($perm);

        $result = Youpii_Gutenberg_Adapter::get_document($request);
        $after = WordPressHarness::snapshot();

        $this->assertSame($before['posts'], $after['posts'], 'GET mutated posts table');
        $this->assertSame([], WordPressHarness::$writeLog, 'GET called a write function');
        $this->assertIsArray($result);
        $this->assertSame('wp-1', $result['document_id']);
    }

    public function test_dispatch_preview_does_not_mutate_db(): void
    {
        Youpii_Gutenberg_Adapter::register_routes();
        $blocks = [[
            'blockName' => 'core/paragraph',
            'attrs' => [],
            'innerBlocks' => [],
            'innerHTML' => '<p>preview</p>',
            'innerContent' => ['<p>preview</p>'],
        ]];
        $request = new WP_REST_Request(['id' => 1, 'blocks' => $blocks]);

        $before = WordPressHarness::snapshot();
        $result = Youpii_Gutenberg_Adapter::serialize_preview($request);
        $after = WordPressHarness::snapshot();

        $this->assertSame($before['posts'], $after['posts'], 'preview mutated posts');
        $this->assertSame([], WordPressHarness::$writeLog, 'preview called a write function');
        $this->assertFalse($result['persisted']);
    }

    public function test_no_write_hooks_registered_by_bridge(): void
    {
        Youpii_Gutenberg_Adapter::register_routes();
        $writeHooks = [
            'save_post', 'wp_insert_post', 'publish_post', 'publish_page',
            'transition_post_status', 'wp_after_insert_post',
            'updated_post_meta', 'added_post_meta',
        ];
        foreach ($writeHooks as $hook) {
            $this->assertArrayNotHasKey($hook, WordPressHarness::$hooks, "Write hook registered: $hook");
        }
        // The only thing the adapter does is register REST routes; it does not
        // itself call add_action. Confirm the hook registry stayed empty of writes.
        $this->assertSame([], WordPressHarness::$writeLog);
    }

    public function test_exhaustive_write_instrumentation_catches_calls(): void
    {
        // Prove the instrumentation works: a direct call is recorded.
        wp_update_post(['ID' => 1, 'post_title' => 'hacked']);
        $this->assertCount(1, WordPressHarness::$writeLog);
        $this->assertSame('wp_update_post', WordPressHarness::$writeLog[0]['fn']);
        // And the posts table was NOT actually mutated by the stub.
        $this->assertSame('Home', WordPressHarness::$posts[1]['post_title']);
    }
}
