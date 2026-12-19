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

    /** Prefixes of dynamic write hooks (save_post_page, publish_post_custom, …). */
    private const WRITE_HOOK_PREFIXES = [
        'save_post_', 'publish_', 'transition_post_status',
        'added_post_meta', 'updated_post_meta', 'deleted_post_meta',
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
        // Strip MySQL comments: /* ... */, -- ..., and # ...
        $clean = preg_replace('/\/\*.*?\*\//s', ' ', $sql) ?? $sql;
        $clean = preg_replace('/--[^\n]*/', ' ', $clean) ?? $clean;
        $clean = preg_replace('/#[^\n]*/', ' ', $clean) ?? $clean;
        $clean = ltrim($clean);
        // CTE: WITH ... INSERT/UPDATE/DELETE
        $isCteWrite = (bool) preg_match(
            '/^WITH\b[\s\S]*\b(INSERT|UPDATE|DELETE|REPLACE)\b/i',
            $clean
        );
        $isDirect = (bool) preg_match(
            '/^(INSERT|UPDATE|DELETE|REPLACE|ALTER|DROP|TRUNCATE|CREATE|RENAME)\b/i',
            $clean
        );
        if ($isCteWrite || $isDirect) {
            $this->mutatingSql[] = substr($clean, 0, 200);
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
        // Dynamic hooks: save_post_page, publish_my_cpt, etc.
        foreach ($this->executedHooks as $fired) {
            foreach (self::WRITE_HOOK_PREFIXES as $prefix) {
                if (str_starts_with($fired, $prefix) && $fired !== $prefix) {
                    $this->fail("Dynamic write hook executed: $fired");
                }
            }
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
        $known = [
            $wpdb->posts => 'ID',
            $wpdb->postmeta => 'meta_id',
            $wpdb->options => 'option_id',
            $wpdb->comments => 'comment_ID',
            $wpdb->terms => 'term_id',
            $wpdb->term_taxonomy => 'term_taxonomy_id',
            $wpdb->term_relationships => 'object_id, term_taxonomy_id',
        ];
        // Discover any custom table with the WP prefix (covers plugin tables).
        $all = $wpdb->get_col("SHOW TABLES LIKE '{$wpdb->prefix}%'");
        $tables = $known;
        foreach ($all as $t) {
            if (!isset($tables[$t])) {
                $tables[$t] = '1'; // stable order fallback
            }
        }
        $snap = [];
        foreach ($tables as $table => $order) {
            $rows = $wpdb->get_results("SELECT * FROM `{$table}` ORDER BY {$order}", ARRAY_A);
            // Preserve NULL vs empty string: encode null as a sentinel.
            $normalized = array_map(static function ($row) {
                $out = [];
                foreach ($row as $k => $v) {
                    $out[$k] = $v === null ? "\0NULL" : (string) $v;
                }
                return $out;
            }, $rows ?: []);
            $snap[$table] = $normalized;
        }
        return $snap;
    }

    public function test_sql_interceptor_catches_cte_and_mysql_comments(): void
    {
        $this->resetTraces();
        // Direct with # comment
        $this->captureMutatingSql("# noise\nUPDATE wp_posts SET post_title = 'x'");
        // Block comment before UPDATE
        $this->captureMutatingSql("/* hide */ UPDATE wp_posts SET post_title = 'y'");
        // CTE write
        $this->captureMutatingSql("WITH cte AS (SELECT 1 AS id) UPDATE wp_posts SET post_title = 'z' WHERE ID IN (SELECT id FROM cte)");
        // Benign SELECT must not be captured
        $this->captureMutatingSql("SELECT * FROM wp_posts");
        $this->assertCount(3, $this->mutatingSql, 'CTE and commented writes must be captured, SELECT must not');
    }

    public function test_snapshot_distinguishes_null_and_empty_string(): void
    {
        global $wpdb;
        // Use options as a scratch table that the suite rolls back.
        $wpdb->query("INSERT INTO {$wpdb->options} (option_name, option_value, autoload) VALUES ('youpii_null_test', NULL, 'no')");
        $wpdb->query("INSERT INTO {$wpdb->options} (option_name, option_value, autoload) VALUES ('youpii_empty_test', '', 'no')");
        $snap = $this->lineByLineSnapshot();
        $opts = $snap[$wpdb->options];
        $nullRow = null;
        $emptyRow = null;
        foreach ($opts as $row) {
            if (($row['option_name'] ?? '') === 'youpii_null_test') {
                $nullRow = $row;
            }
            if (($row['option_name'] ?? '') === 'youpii_empty_test') {
                $emptyRow = $row;
            }
        }
        $this->assertNotNull($nullRow);
        $this->assertNotNull($emptyRow);
        $this->assertSame("\0NULL", $nullRow['option_value'], 'NULL must not collapse to empty string');
        $this->assertSame('', $emptyRow['option_value'], 'empty string must stay empty');
        $this->assertNotSame($nullRow['option_value'], $emptyRow['option_value']);
    }

}
