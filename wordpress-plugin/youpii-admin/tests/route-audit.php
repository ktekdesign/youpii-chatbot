<?php
/**
 * Route / hook audit for Youpii_Gutenberg_Adapter (read-only).
 *
 * After rest_api_init the only routes that must exist under youpii/v1 are:
 *   - GET  /youpii/v1/documents/(?P<id>\d+)
 *   - POST /youpii/v1/documents/(?P<id>\d+)/serialize-preview
 *
 * No write, update, publish, or delete routes are registered.
 *
 * Manual verification (in a WP test environment):
 *   $routes = rest_get_server()->get_routes();
 *   $youpii = array_filter(array_keys($routes), fn($r) => str_starts_with($r, '/youpii/v1/'));
 *   // Assert count === 2 and no method contains PUT/PATCH/DELETE for write paths.
 */
