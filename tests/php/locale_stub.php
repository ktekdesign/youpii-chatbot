<?php
// Textes du thème selon la langue de WordPress (get_locale).
define('ABSPATH', '/');
function add_action($h, $cb) {} function add_filter($h, $cb, ...$a) {}
function get_locale() { return $GLOBALS['argv'][1]; }
require __DIR__ . '/../../youpii/wordpress_theme/youpii/functions.php';
echo youpii_theme_t('whatsapp') . '|' . youpii_theme_t('messages') . "\n";
