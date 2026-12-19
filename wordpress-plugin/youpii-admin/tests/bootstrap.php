<?php
/**
 * Minimal bootstrap for ValidateBlocksBoundaryTest.
 *
 * Defines ABSPATH (required by the adapter guard), provides WP_Error
 * and a no-op __() translation stub, then loads the adapter.
 * Does not boot WordPress and enables no write path.
 */

declare(strict_types=1);

// Adapter exits if ABSPATH is not defined.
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

// Minimal translation stub. The adapter calls __() for error messages.
// This stub returns the string unchanged so tests can run without WordPress.
if (!function_exists('__')) {
    function __(string $text, string $domain = 'default'): string
    {
        return $text;
    }
}

$adapter = __DIR__ . '/../includes/class-youpii-gutenberg-adapter.php';
if (!is_file($adapter)) {
    $adapter = dirname(__DIR__, 2) . '/wordpress-plugin/youpii-admin/includes/class-youpii-gutenberg-adapter.php';
}
require_once $adapter;
