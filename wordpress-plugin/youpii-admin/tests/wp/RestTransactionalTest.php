<?php
declare(strict_types=1);

/**
 * Real WordPress REST integration test — no false positives.
 *
 * - Loads the real plugin bootstrap (youpii-admin.php) so routes come from
 *   the plugin's rest_api_init hook, not a test double.
 * - Line-by-line snapshot of every content table (posts, postmeta, options,
 *   comments, terms, term_taxonomy, term_relationships).
 * - Robust mutating-SQL interception (comments stripped, case-insensitive,
 *   leading noise ignored).
 * - Executed write hooks asserted on both GET and POST.
 *
 * No write or publish.
 */

// Real plugin bootstrap. Defines constants and registers rest_api_init.
require_once dirname(__DIR__, 2) . '/youpii-admin.php';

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
        'pre_post_update',
    ];

    public function set_up(): void
    {
        parent::set_up();

        $this->adminId = self::factory()->user->create(['role' => 'administrator']);
        wp_set_current_user($this->adminId);

        $this->postId = self::factory()->post->create([
            'post_type' => 'page',
            'post_title' => 'Readonly Page',
            'post_status' => 'draft',
            'post_author' => $this->adminId,
            'post_content' => '<!-- wp:paragraph --><p>hello</p><!-- /wp:paragraph -->',
        ]);

        // Plugin's rest_api_init is already registered by youpii-admin.php.
        rest_get_server();
        $this->installInterceptors();
    }

    public function tear_down(): void
    {
        remove_filter('query', [$this, 'captureMutatingSql']);
        parent::tear_down();
    }

    public function test_get_line_by_line_snapshot_and_robust_sql(): void
    {
        $before = $this->lineByLineSnapshot();
        $this->resetTraces();

        $request = new WP_REST_Request('GET', '/youpii/v1/documents/' . $this->postId);
        $response = rest_do_request($request);

        $this->assertSame(200, $response->get_status(), wp_json_encode($response->get_data()));
        $this->assertSame('wp-' . $this->postId, $response->get_data()['document_id']);
        $this->assertSame($before, $this->lineByLineSnapshot(), 'GET mutated a table row');
        $this->assertSame([], $this->mutatingSql, 'GET emitted mutating SQL: ' . implode(' | ', $this->mutatingSql));
        $this->assertNoWriteHooksExecuted();
    }

    public function test_preview_line_by_line_snapshot_and_robust_sql(): void
    {
        $blocks = [[
            'blockName' => 'core/paragraph',
            'attrs' => [],
            'innerBlocks' => [],
            'innerHTML' => '<p>preview</p>',
            'innerContent' => ['<p>preview</p>'],
        ]];
        $before = $this->lineByLineSnapshot();
        $this->resetTraces();

        $request = new WP_REST_Request(
            'POST',
            '/youpii/v1/documents/' . $this->postId . '/serialize-preview'
        );
        $request->set_body_params(['blocks' => $blocks]);
        $response = rest_do_request($request);

        $this->assertSame(200, $response->get_status(), wp_json_encode($response->get_data()));
        $this->assertFalse($response->get_data()['persisted']);
        $this->assertSame($before, $this->lineByLineSnapshot(), 'preview mutated a table row');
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

        wp_set_current_user(0);
        $get = new WP_REST_Request('GET', '/youpii/v1/documents/' . $this->postId);
        $this->assertContains(rest_do_request($get)->get_status(), [401, 403]);

        $post = new WP_REST_Request('POST', '/youpii/v1/documents/' . $this->postId . '/serialize-preview');
        $post->set_body_params(['blocks' => $blocks]);
        $this->assertContains(rest_do_request($post)->get_status(), [401, 403]);

        $sub = self::factory()->user->create(['role' => 'subscriber']);
        wp_set_current_user($sub);
        $this->assertSame(403, rest_do_request($get)->get_status());
        $this->assertSame(403, rest_do_request($post)->get_status());

        wp_set_current_user($this->adminId);
        $this->assertSame(404, rest_do_request(new WP_REST_Request('GET', '/youpii/v1/documents/999999'))->get_status());
        $missingPost = new WP_REST_Request('POST', '/youpii/v1/documents/999999/serialize-preview');
        $missingPost->set_body_params(['blocks' => $blocks]);
        $this->assertSame(404, rest_do_request($missingPost)->get_status());
    }

    public function test_plugin_bootstrap_registers_only_readonly_routes(): void
    {
        $server = rest_get_server();
        $routes = $server->get_routes();
        $this->assertArrayHasKey('/youpii/v1/documents/(?P<id>\\d+)', $routes);
        $this->assertArrayHasKey('/youpii/v1/documents/(?P<id>\\d+)/serialize-preview', $routes);

        // No other youpii route that looks like a write.
        foreach (array_keys($routes) as $route) {
            if (str_starts_with($route, '/youpii/v1/')) {
                $this->assertDoesNotMatchRegularExpression(
                    '/(update|publish|save|delete|create)/i',
                    $route,
                    "Unexpected write-like route: $route"
                );
            }
        }
    }

    /**
     * Robust SQL capture. Strips comments and leading noise so
     * "  /* x *\/ UPDATE" and "update" are both caught.
     */
    public function captureMutatingSql(string $sql): string
    {
        $clean = preg_replace('/\/\*.*?\*\//s', '', $sql) ?? $sql;
        $clean = preg_replace('/--[^\n]*/', '', $clean) ?? $clean;
        $clean = ltrim($clean);
        if (preg_match('/^(INSERT|UPDATE|DELETE|REPLACE|ALTER|DROP|TRUNCATE|CREATE|RENAME)\b/i', $clean)) {
            $this->mutatingSql[] = substr($clean, 0, 180);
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
            $this->assertNotContains(
                $hook,
                $this->executedHooks,
                "Write hook actually executed during request: $hook"
            );
        }
    }

    /**
     * Line-by-line snapshot. Fetches every row, sorts by primary key,
     * and returns a stable JSON representation. Any single-cell change
     * is visible. Avoids CHECKSUM TABLE false confidence.
     */
    private function lineByLineSnapshot(): array
    {
        global $wpdb;
        $tables = [
            $wpdb->posts => 'ID',
            $wpdb->postmeta => 'meta_id',
            $wpdb->options => 'option_id',
            $wpdb->comments => 'comment_ID',
            $wpdb->terms => 'term_id',
            $wpdb->term_taxonomy => 'term_taxonomy_id',
            $wpdb->term_relationships => 'object_id, term_taxonomy_id',
        ];
        $snap = [];
        foreach ($tables as $table => $order) {
            $rows = $wpdb->get_results("SELECT * FROM {$table} ORDER BY {$order}", ARRAY_A);
            // Normalize to strings so 1 and "1" compare equal.
            $normalized = array_map(static function ($row) {
                return array_map(static fn($v) => (string) $v, $row);
            }, $rows ?: []);
            $snap[$table] = $normalized;
        }
        return $snap;
    }
}
