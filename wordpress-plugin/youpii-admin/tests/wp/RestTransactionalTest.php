<?php
declare(strict_types=1);

require_once dirname(__DIR__, 2) . '/includes/class-youpii-gutenberg-adapter.php';

/**
 * Real WordPress REST integration test.
 *
 * Uses the WordPress PHPUnit suite transactional DB and native rest_do_request.
 * Covers:
 * - Full DB snapshot (posts + postmeta) before/after
 * - Interception of mutating SQL (INSERT/UPDATE/DELETE/REPLACE)
 * - Hooks actually executed during the request
 * - Negative REST permissions (anonymous, subscriber)
 *
 * No write or publish path is exercised by the adapter.
 */

class RestTransactionalTest extends WP_UnitTestCase
{
    private int $postId;
    private int $adminId;

    /** @var list<string> */
    private array $mutatingSql = [];

    /** @var list<string> */
    private array $executedHooks = [];

    public function set_up(): void
    {
        parent::set_up();

        add_action('rest_api_init', [Youpii_Gutenberg_Adapter::class, 'register_routes']);

        $this->adminId = self::factory()->user->create(['role' => 'administrator']);
        wp_set_current_user($this->adminId);

        $this->postId = self::factory()->post->create([
            'post_type' => 'page',
            'post_title' => 'Readonly Page',
            'post_status' => 'draft',
            'post_author' => $this->adminId,
            'post_content' => '<!-- wp:paragraph --><p>hello</p><!-- /wp:paragraph -->',
        ]);

        rest_get_server();
        $this->installInterceptors();
    }

    public function tear_down(): void
    {
        remove_filter('query', [$this, 'captureMutatingSql']);
        parent::tear_down();
    }

    public function test_native_dispatch_get_full_db_snapshot_and_no_mutating_sql(): void
    {
        $before = $this->fullSnapshot();
        $this->mutatingSql = [];
        $this->executedHooks = [];

        $request = new WP_REST_Request('GET', '/youpii/v1/documents/' . $this->postId);
        $response = rest_do_request($request);

        $after = $this->fullSnapshot();

        $this->assertSame(200, $response->get_status(), wp_json_encode($response->get_data()));
        $this->assertSame('wp-' . $this->postId, $response->get_data()['document_id']);
        $this->assertSame($before, $after, 'GET mutated DB (posts or postmeta)');
        $this->assertSame([], $this->mutatingSql, 'GET emitted mutating SQL: ' . implode('; ', $this->mutatingSql));
        $this->assertNoWriteApiInAdapter();
    }

    public function test_native_dispatch_preview_full_db_snapshot_and_no_mutating_sql(): void
    {
        $blocks = [[
            'blockName' => 'core/paragraph',
            'attrs' => [],
            'innerBlocks' => [],
            'innerHTML' => '<p>preview</p>',
            'innerContent' => ['<p>preview</p>'],
        ]];
        $before = $this->fullSnapshot();
        $this->mutatingSql = [];
        $this->executedHooks = [];

        $request = new WP_REST_Request(
            'POST',
            '/youpii/v1/documents/' . $this->postId . '/serialize-preview'
        );
        $request->set_body_params(['blocks' => $blocks]);
        $response = rest_do_request($request);

        $after = $this->fullSnapshot();

        $this->assertSame(200, $response->get_status(), wp_json_encode($response->get_data()));
        $this->assertFalse($response->get_data()['persisted']);
        $this->assertSame($before, $after, 'preview mutated DB');
        $this->assertSame([], $this->mutatingSql, 'preview emitted mutating SQL');
    }

    public function test_negative_permissions_anonymous_and_subscriber(): void
    {
        // Anonymous
        wp_set_current_user(0);
        $request = new WP_REST_Request('GET', '/youpii/v1/documents/' . $this->postId);
        $response = rest_do_request($request);
        $this->assertContains($response->get_status(), [401, 403], 'anonymous must be rejected');

        // Subscriber (cannot edit others' pages)
        $sub = self::factory()->user->create(['role' => 'subscriber']);
        wp_set_current_user($sub);
        $response = rest_do_request($request);
        $this->assertSame(403, $response->get_status(), 'subscriber must be forbidden');

        // Missing post
        wp_set_current_user($this->adminId);
        $missing = new WP_REST_Request('GET', '/youpii/v1/documents/999999');
        $response = rest_do_request($missing);
        $this->assertSame(404, $response->get_status(), 'missing post must be 404');
    }

    public function test_executed_hooks_contain_no_write_hooks(): void
    {
        $this->executedHooks = [];
        $request = new WP_REST_Request('GET', '/youpii/v1/documents/' . $this->postId);
        rest_do_request($request);

        $writeHooks = [
            'save_post', 'wp_insert_post', 'publish_post', 'publish_page',
            'transition_post_status', 'wp_after_insert_post',
            'updated_post_meta', 'added_post_meta', 'deleted_post_meta',
        ];
        foreach ($writeHooks as $hook) {
            $this->assertNotContains($hook, $this->executedHooks, "Write hook executed: $hook");
        }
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
        $this->assertNoWriteApiInAdapter();
    }

    public function captureMutatingSql(string $sql): string
    {
        $trimmed = ltrim($sql);
        if (preg_match('/^(INSERT|UPDATE|DELETE|REPLACE|ALTER|DROP|TRUNCATE)\b/i', $trimmed)) {
            // Ignore the test suite's own bookkeeping if any; record everything else.
            $this->mutatingSql[] = substr($trimmed, 0, 120);
        }
        return $sql;
    }

    private function installInterceptors(): void
    {
        add_filter('query', [$this, 'captureMutatingSql']);

        // Record every hook that fires.
        add_action('all', function ($hook) {
            $this->executedHooks[] = (string) $hook;
        }, 1);
    }

    private function fullSnapshot(): array
    {
        global $wpdb;
        $posts = $wpdb->get_results(
            $wpdb->prepare(
                "SELECT ID, post_title, post_content, post_status, post_modified_gmt, post_author
                 FROM {$wpdb->posts} WHERE ID = %d",
                $this->postId
            ),
            ARRAY_A
        );
        $meta = $wpdb->get_results(
            $wpdb->prepare(
                "SELECT meta_key, meta_value FROM {$wpdb->postmeta} WHERE post_id = %d ORDER BY meta_id",
                $this->postId
            ),
            ARRAY_A
        );
        return ['posts' => $posts, 'meta' => $meta];
    }

    private function assertNoWriteApiInAdapter(): void
    {
        $src = file_get_contents(dirname(__DIR__, 2) . '/includes/class-youpii-gutenberg-adapter.php');
        foreach (['wp_insert_post', 'wp_update_post', 'wp_publish_post', 'update_post_meta'] as $fn) {
            $this->assertStringNotContainsString($fn, $src);
        }
    }
}
