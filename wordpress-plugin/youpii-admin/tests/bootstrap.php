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

$adapter = __DIR__ . '/../includes/class-youpii-gutenberg-adapter.php';
if (!is_file($adapter)) {
    $adapter = dirname(__DIR__, 2) . '/wordpress-plugin/youpii-admin/includes/class-youpii-gutenberg-adapter.php';
}
require_once $adapter;
