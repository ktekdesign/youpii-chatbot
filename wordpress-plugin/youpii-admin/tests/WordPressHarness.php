<?php
/**
 * Lightweight WordPress harness for read-only integration tests.
 *
 * Provides:
 * - In-memory posts table with snapshot/restore
 * - REST route registry + dispatch
 * - Hook registry (add_action / do_action) with full recording
 * - Write instrumentation: any call to a mutating API is recorded
 *
 * This is not a full WordPress install. It is sufficient to prove that
 * the Gutenberg adapter's GET and serialize-preview paths do not mutate
 * state and do not register write hooks.
 *
 * No write or publish path is enabled.
 */

declare(strict_types=1);

final class WordPressHarness
{
    /** @var array<int, array<string, mixed>> */
    public static array $posts = [];

    /** @var array<string, list<callable>> */
    public static array $hooks = [];

    /** @var list<array{hook: string, args: array}> */
    public static array $hookLog = [];

    /** @var list<array{fn: string, args: array}> */
    public static array $writeLog = [];

    /** @var array<string, array{methods: string, callback: callable, permission: callable}> */
    public static array $routes = [];

    public static function reset(): void
    {
        self::$posts = [];
        self::$hooks = [];
        self::$hookLog = [];
        self::$writeLog = [];
        self::$routes = [];
    }

    public static function snapshot(): array
    {
        return [
            'posts' => self::$posts,
            'hooks' => array_map(static fn($cbs) => count($cbs), self::$hooks),
            'writes' => self::$writeLog,
        ];
    }

    public static function insertPost(array $data): int
    {
        $id = count(self::$posts) + 1;
        self::$posts[$id] = array_merge([
            'ID' => $id,
            'post_type' => 'page',
            'post_status' => 'draft',
            'post_title' => '',
            'post_name' => '',
            'post_excerpt' => '',
            'post_content' => '',
            'post_modified_gmt' => '2026-01-01 00:00:00',
        ], $data, ['ID' => $id]);
        return $id;
    }

    public static function recordWrite(string $fn, array $args): void
    {
        self::$writeLog[] = ['fn' => $fn, 'args' => $args];
    }
}

// --- Hook API ---
if (!function_exists('add_action')) {
    function add_action(string $hook, callable $cb, int $priority = 10, int $accepted = 1): void
    {
        WordPressHarness::$hooks[$hook][] = $cb;
    }
}
if (!function_exists('add_filter')) {
    function add_filter(string $hook, callable $cb, int $priority = 10, int $accepted = 1): void
    {
        add_action($hook, $cb, $priority, $accepted);
    }
}
if (!function_exists('do_action')) {
    function do_action(string $hook, ...$args): void
    {
        WordPressHarness::$hookLog[] = ['hook' => $hook, 'args' => $args];
        foreach (WordPressHarness::$hooks[$hook] ?? [] as $cb) {
            $cb(...$args);
        }
    }
}

// --- REST ---
if (!class_exists('WP_REST_Server')) {
    class WP_REST_Server
    {
        public const READABLE = 'GET';
        public const CREATABLE = 'POST';
    }
}
if (!function_exists('register_rest_route')) {
    function register_rest_route(string $ns, string $route, array $args): void
    {
        $key = $ns . $route;
        WordPressHarness::$routes[$key] = [
            'methods' => $args['methods'] ?? '',
            'callback' => $args['callback'] ?? null,
            'permission' => $args['permission_callback'] ?? null,
        ];
    }
}

// --- DB-backed get_post ---
if (!function_exists('get_post')) {
    function get_post($id)
    {
        // Honor the controllable global used by older unit tests.
        if (array_key_exists('__test_get_post', $GLOBALS) && $GLOBALS['__test_get_post'] !== null) {
            $p = $GLOBALS['__test_get_post'];
            if ($p instanceof WP_Post || $p instanceof stdClass) {
                return $p;
            }
        }
        $id = (int) $id;
        if (!isset(WordPressHarness::$posts[$id])) {
            return null;
        }
        $row = WordPressHarness::$posts[$id];
        $post = new WP_Post();
        foreach ($row as $k => $v) {
            $post->$k = $v;
        }
        return $post;
    }
}

// --- Write instrumentation ---
foreach ([
    'wp_insert_post', 'wp_update_post', 'wp_publish_post',
    'wp_trash_post', 'wp_delete_post', 'wp_untrash_post',
    'update_post_meta', 'add_post_meta', 'delete_post_meta',
    'wp_insert_attachment',
] as $__fn) {
    if (!function_exists($__fn)) {
        eval("function $__fn(...\$a) { WordPressHarness::recordWrite('$__fn', \$a); return 0; }");
    }
}
