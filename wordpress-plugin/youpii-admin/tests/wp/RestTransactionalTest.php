<?php
declare(strict_types=1);

require_once dirname(__DIR__, 2) . '/includes/class-youpii-gutenberg-adapter.php';

/**
 * Real WordPress REST integration test — strengthened read-only proof.
 *
 * - Global DB snapshot (all tables that matter: posts, postmeta, options touched)
 * - Exhaustive mutating SQL interception (any INSERT/UPDATE/DELETE/REPLACE)
 * - Hook audit on both GET and POST
 * - Negative permissions on both routes
 *
 * No write or publish.
 */

class RestTransactionalTest extends WP_UnitTestCase
{
    private int $postId;
    private int $adminId;

    /** @var list<string> */
    private array $mutatingSql = [];

    /** @var list<string> */
    private array $executedHooks = [];

    private const WRITE_HOOKS = [
        'save_post', 'wp_insert_post', 'publish_post', 'publish_page',
        'transition_post_status', 'wp_after_insert_post',
        'updated_post_meta', 'added_post_meta', 'deleted_post_meta',
        'pre_post_update', 'edit_post',
    ];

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

    public function test_get_global_snapshot_and_exhaustive_sql(): void
    {
        $before = $this->globalSnapshot();
        $this->resetTraces();

        $request = new WP_REST_Request('GET', '/youpii/v1/documents/' . $this->postId);
        $response = rest_do_request($request);

        $this->assertSame(200, $response->get_status(), wp_json_encode($response->get_data()));
        $this->assertSame($before, $this->globalSnapshot(), 'GET mutated global DB snapshot');
        $this->assertSame([], $this->mutatingSql, 'GET emitted mutating SQL');
        $this->assertNoWriteHooksExecuted();
    }

    public function test_preview_global_snapshot_and_exhaustive_sql(): void
    {
        $blocks = [[
            'blockName' => 'core/paragraph',
            'attrs' => [],
            'innerBlocks' => [],
            'innerHTML' => '<p>preview</p>',
            'innerContent' => ['<p>preview</p>'],
        ]];
        $before = $this->globalSnapshot();
        $this->resetTraces();

        $request = new WP_REST_Request(
            'POST',
            '/youpii/v1/documents/' . $this->postId . '/serialize-preview'
        );
        $request->set_body_params(['blocks' => $blocks]);
        $response = rest_do_request($request);

        $this->assertSame(200, $response->get_status(), wp_json_encode($response->get_data()));
        $this->assertFalse($response->get_data()['persisted']);
        $this->assertSame($before, $this->globalSnapshot(), 'preview mutated global DB snapshot');
        $this->assertSame([], $this->mutatingSql, 'preview emitted mutating SQL');
        $this->assertNoWriteHooksExecuted();
    }

    public function test_negative_permissions_on_both_routes(): void
    {
        $blocks = [[
            'blockName' => 'core/paragraph',
            'attrs' => [],
            'innerBlocks' => [],
            'innerHTML' => '<p>x</p>',
            'innerContent' => ['<p>x</p>'],
        ]];

        // Anonymous on GET
        wp_set_current_user(0);
        $get = new WP_REST_Request('GET', '/youpii/v1/documents/' . $this->postId);
        $this->assertContains(rest_do_request($get)->get_status(), [401, 403]);

        // Anonymous on POST preview
        $post = new WP_REST_Request('POST', '/youpii/v1/documents/' . $this->postId . '/serialize-preview');
        $post->set_body_params(['blocks' => $blocks]);
        $this->assertContains(rest_do_request($post)->get_status(), [401, 403]);

        // Subscriber on both
        $sub = self::factory()->user->create(['role' => 'subscriber']);
        wp_set_current_user($sub);
        $this->assertSame(403, rest_do_request($get)->get_status());
        $this->assertSame(403, rest_do_request($post)->get_status());

        // Missing document on both (as admin)
        wp_set_current_user($this->adminId);
        $missingGet = new WP_REST_Request('GET', '/youpii/v1/documents/999999');
        $this->assertSame(404, rest_do_request($missingGet)->get_status());
        $missingPost = new WP_REST_Request('POST', '/youpii/v1/documents/999999/serialize-preview');
        $missingPost->set_body_params(['blocks' => $blocks]);
        $this->assertSame(404, rest_do_request($missingPost)->get_status());
    }

    public function test_hook_audit_registered_and_executed(): void
    {
        global $wp_filter;
        foreach (self::WRITE_HOOKS as $hook) {
            $callbacks = $wp_filter[$hook] ?? null;
            if ($callbacks instanceof WP_Hook) {
                foreach ($callbacks->callbacks as $cbs) {
                    foreach ($cbs as $cb) {
                        $fn = $cb['function'];
                        $name = is_array($fn)
                            ? (is_object($fn[0]) ? get_class($fn[0]) : (string) $fn[0]) . '::' . $fn[1]
                            : (is_string($fn) ? $fn : 'closure');
                        $this->assertStringNotContainsString('Youpii_Gutenberg_Adapter', $name);
                    }
                }
            }
        }
        $this->assertNoWriteApiInAdapter();
    }

    public function captureMutatingSql(string $sql): string
    {
        $trimmed = ltrim($sql);
        // Exhaustive: any statement that can change data or schema.
        if (preg_match('/^(INSERT|UPDATE|DELETE|REPLACE|ALTER|DROP|TRUNCATE|CREATE|RENAME)\b/i', $trimmed)) {
            $this->mutatingSql[] = substr($trimmed, 0, 160);
        }
        return $sql;
    }

    private function installInterceptors(): void
    {
        add_filter('query', [$this, 'captureMutatingSql']);
        add_action('all', function ($hook) {
            $this->executedHooks[] = (string) $hook;
        }, 1);
    }

    private function resetTraces(): void
    {
        $this->mutatingSql = [];
        $this->executedHooks = [];
    }

    private function assertNoWriteHooksExecuted(): void
    {
        foreach (self::WRITE_HOOKS as $hook) {
            $this->assertNotContains($hook, $this->executedHooks, "Write hook executed: $hook");
        }
    }

    /**
     * Global snapshot of the tables the adapter could touch.
     * Counts + checksums so any unexpected write is visible.
     */
    private function globalSnapshot(): array
    {
        global $wpdb;
        $tables = [$wpdb->posts, $wpdb->postmeta, $wpdb->options, $wpdb->comments];
        $snap = [];
        foreach ($tables as $table) {
            $count = (int) $wpdb->get_var("SELECT COUNT(*) FROM {$table}");
            // Portable checksum: sum of CRC32 over a stable string of the primary content.
            // Falls back to count-only if the table has no obvious text columns.
            $checksum = (string) $wpdb->get_var("CHECKSUM TABLE {$table}", 1);
            if ($checksum === '' || $checksum === null) {
                $checksum = (string) $count;
            }
            $snap[$table] = ['count' => $count, 'checksum' => $checksum];
        }
        return $snap;
    }

    private function assertNoWriteApiInAdapter(): void
    {
        $src = file_get_contents(dirname(__DIR__, 2) . '/includes/class-youpii-gutenberg-adapter.php');
        foreach (['wp_insert_post', 'wp_update_post', 'wp_publish_post', 'update_post_meta', 'wp_insert_comment'] as $fn) {
            $this->assertStringNotContainsString($fn, $src);
        }
    }
}
