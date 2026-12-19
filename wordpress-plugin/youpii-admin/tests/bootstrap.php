<?php
/**
 * Minimal bootstrap for read-only adapter tests.
 *
 * Defines ABSPATH, WP_Error, __(), and controllable stubs for
 * get_post / current_user_can so permission tests can run without WordPress.
 * Enables no write path.
 */

declare(strict_types=1);

if (!defined('ABSPATH')) {
    define('ABSPATH', __DIR__ . '/');
}

require_once __DIR__ . '/WordPressHarness.php';

if (!class_exists('WP_Error')) {
    class WP_Error
    {
        private string $code;
        private string $message;
        private array $data;

        public function __construct(string $code = '', string $message = '', array $data = [])
        {
            $this->code = $code;
            $this->message = $message;
            $this->data = $data;
        }

        public function get_error_code(): string
        {
            return $this->code;
        }
    }
}

if (!function_exists('is_wp_error')) {
    function is_wp_error($thing): bool
    {
        return $thing instanceof WP_Error;
    }
}

if (!function_exists('__')) {
    function __(string $text, string $domain = 'default'): string
    {
        return $text;
    }
}

// Controllable stubs for permission tests.
if (!function_exists('get_post')) {
    function get_post($id)
    {
        $post = $GLOBALS['__test_get_post'] ?? null;
        if ($post === null) {
            return null;
        }
        // Minimal WP_Post stand-in
        if (!($post instanceof stdClass)) {
            return $post;
        }
        $post->ID = $post->ID ?? $id;
        return $post;
    }
}

if (!function_exists('current_user_can')) {
    function current_user_can(string $cap, ...$args): bool
    {
        return (bool) ($GLOBALS['__test_current_user_can'] ?? false);
    }
}

// Fake WP_Post class so instanceof checks pass.
if (!class_exists('WP_Post')) {
    class WP_Post extends stdClass {}
}


if (!class_exists('WP_REST_Request')) {
    class WP_REST_Request implements ArrayAccess
    {
        public function __construct(private array $params = []) {}
        public function offsetExists(mixed $offset): bool { return isset($this->params[$offset]); }
        public function offsetGet(mixed $offset): mixed { return $this->params[$offset] ?? null; }
        public function offsetSet(mixed $offset, mixed $value): void { $this->params[$offset] = $value; }
        public function offsetUnset(mixed $offset): void { unset($this->params[$offset]); }
        public function get_param(string $key) { return $this->params[$key] ?? null; }
    }
}


// Stubs for get_document / serialize_preview (read-only path).
if (!function_exists('parse_blocks')) {
    function parse_blocks(string $content): array
    {
        return $GLOBALS['__test_parse_blocks'] ?? [];
    }
}
if (!function_exists('serialize_blocks')) {
    function serialize_blocks(array $blocks): string
    {
        return $GLOBALS['__test_serialize_blocks'] ?? '';
    }
}
if (!function_exists('rest_ensure_response')) {
    function rest_ensure_response($data)
    {
        return $data; // return plain data so tests can assert directly
    }
}
if (!function_exists('wp_get_post_revisions')) {
    function wp_get_post_revisions($id, $args = [])
    {
        return $GLOBALS['__test_revisions'] ?? [];
    }
}
if (!function_exists('get_the_title')) {
    function get_the_title($post)
    {
        return is_object($post) ? ($post->post_title ?? '') : '';
    }
}
if (!function_exists('mysql_to_rfc3339')) {
    function mysql_to_rfc3339(string $date): string
    {
        return $date;
    }
}
if (!function_exists('array_key_first')) {
    function array_key_first(array $arr)
    {
        foreach ($arr as $k => $v) return $k;
        return null;
    }
}
// Write spy: any call to a write function records itself and fails the test.
foreach (['wp_update_post','wp_insert_post','wp_publish_post','update_post_meta'] as $fn) {
    if (!function_exists($fn)) {
        eval("function $fn(...\$args) { \$GLOBALS['__test_writes'][] = '$fn'; return 0; }");
    }
}

$adapter = __DIR__ . '/../includes/class-youpii-gutenberg-adapter.php';
if (!is_file($adapter)) {
    $adapter = dirname(__DIR__, 2) . '/wordpress-plugin/youpii-admin/includes/class-youpii-gutenberg-adapter.php';
}
require_once $adapter;
