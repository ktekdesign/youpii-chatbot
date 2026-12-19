<?php
// Load polyfills then the WordPress test suite bootstrap.
$polyfills = __DIR__ . '/../../../../vendor/autoload.php';
if (!is_file($polyfills)) {
    $polyfills = '/home/runner/work/youpii-chatbot/youpii-chatbot/vendor/autoload.php';
}
if (is_file($polyfills)) {
    require_once $polyfills;
}
define('WP_TESTS_PHPUNIT_POLYFILLS_PATH', dirname($polyfills) . '/yoast/phpunit-polyfills');
require_once '/tmp/wordpress-tests-lib/includes/bootstrap.php';
