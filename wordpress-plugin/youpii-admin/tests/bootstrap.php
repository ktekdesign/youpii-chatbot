<?php
/**
 * Minimal bootstrap for ValidateBlocksBoundaryTest.
 *
 * Provides the WP_Error class and loads the adapter.
 * Sufficient for testing the pure validation logic of validate_blocks().
 * Does not boot WordPress and does not enable any write path.
 */

declare(strict_types=1);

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

// Load the adapter (path relative to this bootstrap when run from repo root)
$adapter = __DIR__ . '/../includes/class-youpii-gutenberg-adapter.php';
if (!is_file($adapter)) {
    $adapter = dirname(__DIR__, 2) . '/wordpress-plugin/youpii-admin/includes/class-youpii-gutenberg-adapter.php';
}
require_once $adapter;
