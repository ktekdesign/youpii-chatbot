<?php
/**
 * Plugin Name: Youpii — Administration du site
 * Description: Interface d'administration simplifiée Youpii pour gérer les pages, les médias et les réglages du site.
 * Version: 0.1.1
 * Requires at least: 6.4
 * Requires PHP: 8.0
 * Author: Youpii
 * Text Domain: youpii-admin
 */

if (!defined('ABSPATH')) {
    exit;
}

define('YOUPII_ADMIN_VERSION', '0.1.1');
define('YOUPII_ADMIN_FILE', __FILE__);
define('YOUPII_ADMIN_DIR', plugin_dir_path(__FILE__));
define('YOUPII_ADMIN_URL', plugin_dir_url(__FILE__));

// Reconciled with merged PR #4 bootstrap.
require_once YOUPII_ADMIN_DIR . 'includes/class-youpii-admin.php';
// Read-only Gutenberg adapter (import + serialize-preview only).
require_once YOUPII_ADMIN_DIR . 'includes/class-youpii-gutenberg-adapter.php';

register_activation_hook(__FILE__, ['Youpii_Admin', 'activate']);
register_deactivation_hook(__FILE__, ['Youpii_Admin', 'deactivate']);

add_action('plugins_loaded', static function (): void {
    Youpii_Admin::instance();
});

// Wire the read-only bridge. No write/update/publish routes are registered.
add_action('rest_api_init', static function (): void {
    Youpii_Gutenberg_Adapter::register_routes();
});
