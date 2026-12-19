<?php
declare(strict_types=1);

require_once dirname(__DIR__, 2) . '/includes/class-youpii-gutenberg-adapter.php';

/**
 * Real WordPress REST integration test.
 *
 * Uses the WordPress PHPUnit suite transactional DB and native rest_do_request.
 * Routes are registered on rest_api_init to avoid doing_it_wrong.
 * No write or publish path is exercised by the adapter.
 */

class RestTransactionalTest extends WP_UnitTestCase
{
    private int $postId;
    private int $adminId;

    public function set_up(): void
    {
        parent::set_up();

        // Register routes the WordPress way (inside rest_api_init).
        add_action('rest_api_init', [Youpii_Gutenberg_Adapter::class, 'register_routes']);

        // Administrator who owns the page, so edit_post succeeds.
        $this->adminId = self::factory()->user->create(['role' => 'administrator']);
        wp_set_current_user($this->adminId);

        $this->postId = self::factory()->post->create([
            'post_type' => 'page',
            'post_title' => 'Readonly Page',
            'post_status' => 'draft',
            'post_author' => $this->adminId,
            'post_content' => '<!-- wp:paragraph --><p>hello</p><!-- /wp:paragraph -->',
        ]);

        // Force server build so routes are registered.
        rest_get_server();
    }

    public function test_native_dispatch_get_does_not_mutate_posts(): void
    {
        $before = $this->postsSnapshot();
        $request = new WP_REST_Request('GET', '/youpii/v1/documents/' . $this->postId);
        $response = rest_do_request($request);
        $after = $this->postsSnapshot();

        $this->assertSame(
            200,
            $response->get_status(),
            'GET status: ' . wp_json_encode($response->get_data())
        );
        $data = $response->get_data();
        $this->assertSame('wp-' . $this->postId, $data['document_id']);
        $this->assertSame($before, $after, 'GET mutated the posts table');
        $this->assertNoWriteApiInAdapter();
    }

    public function test_native_dispatch_preview_does_not_mutate_posts(): void
    {
        $blocks = [[
            'blockName' => 'core/paragraph',
            'attrs' => [],
            'innerBlocks' => [],
            'innerHTML' => '<p>preview</p>',
            'innerContent' => ['<p>preview</p>'],
        ]];
        $before = $this->postsSnapshot();
        $request = new WP_REST_Request(
            'POST',
            '/youpii/v1/documents/' . $this->postId . '/serialize-preview'
        );
        $request->set_body_params(['blocks' => $blocks]);
        $response = rest_do_request($request);
        $after = $this->postsSnapshot();

        $this->assertSame(
            200,
            $response->get_status(),
            'preview status: ' . wp_json_encode($response->get_data())
        );
        $data = $response->get_data();
        $this->assertFalse($data['persisted']);
        $this->assertSame($before, $after, 'serialize-preview mutated the posts table');
        $this->assertNoWriteApiInAdapter();
    }

    public function test_automated_write_audit(): void
    {
        global $wp_filter;
        $writeHooks = [
            'save_post', 'wp_insert_post', 'publish_post', 'publish_page',
            'transition_post_status', 'wp_after_insert_post',
            'updated_post_meta', 'added_post_meta', 'deleted_post_meta',
        ];
        foreach ($writeHooks as $hook) {
            $callbacks = $wp_filter[$hook] ?? null;
            if ($callbacks instanceof WP_Hook) {
                foreach ($callbacks->callbacks as $priority => $cbs) {
                    foreach ($cbs as $cb) {
                        $fn = $cb['function'];
                        $name = is_array($fn)
                            ? (is_object($fn[0]) ? get_class($fn[0]) : (string) $fn[0]) . '::' . $fn[1]
                            : (is_string($fn) ? $fn : 'closure');
                        $this->assertStringNotContainsString(
                            'Youpii_Gutenberg_Adapter',
                            $name,
                            "Adapter registered write hook $hook"
                        );
                    }
                }
            }
        }

        // Also confirm the adapter source itself contains no write API.
        $this->assertNoWriteApiInAdapter();
    }

    private function postsSnapshot(): array
    {
        global $wpdb;
        return $wpdb->get_results(
            $wpdb->prepare(
                "SELECT ID, post_title, post_content, post_status, post_modified_gmt FROM {$wpdb->posts} WHERE ID = %d",
                $this->postId
            ),
            ARRAY_A
        );
    }

    private function assertNoWriteApiInAdapter(): void
    {
        $src = file_get_contents(dirname(__DIR__, 2) . '/includes/class-youpii-gutenberg-adapter.php');
        foreach (['wp_insert_post', 'wp_update_post', 'wp_publish_post', 'update_post_meta'] as $fn) {
            $this->assertStringNotContainsString($fn, $src);
        }
    }
}
