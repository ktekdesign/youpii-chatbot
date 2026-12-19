<?php
/**
 * Read-only REST tests for Youpii_Gutenberg_Adapter.
 *
 * Covers permissions, GET route shape, serialize-preview non-persistence,
 * and a static audit of indirect write hooks.
 *
 * No write or publish.
 */

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class RestReadOnlyTest extends TestCase
{
    private function request(int $id, array $params = []): ArrayAccess
    {
        return new class($id, $params) implements ArrayAccess {
            public function __construct(private int $id, private array $params) {}
            public function offsetExists(mixed $offset): bool { return $offset === 'id' || isset($this->params[$offset]); }
            public function offsetGet(mixed $offset): mixed {
                if ($offset === 'id') return $this->id;
                return $this->params[$offset] ?? null;
            }
            public function offsetSet(mixed $offset, mixed $value): void {}
            public function offsetUnset(mixed $offset): void {}
            public function get_param(string $key) { return $this->params[$key] ?? null; }
        };
    }

    public function test_permission_not_found_when_post_missing(): void
    {
        $GLOBALS['__test_get_post'] = null;
        $result = Youpii_Gutenberg_Adapter::can_edit_document($this->request(999));
        $this->assertInstanceOf(WP_Error::class, $result);
        $this->assertSame('youpii_document_not_found', $result->get_error_code());
    }

    public function test_permission_forbidden_when_cannot_edit(): void
    {
        $post = new WP_Post();
        $post->ID = 1;
        $post->post_type = 'page';
        $GLOBALS['__test_get_post'] = $post;
        $GLOBALS['__test_current_user_can'] = false;
        $result = Youpii_Gutenberg_Adapter::can_edit_document($this->request(1));
        $this->assertInstanceOf(WP_Error::class, $result);
        $this->assertSame('youpii_forbidden', $result->get_error_code());
    }

    public function test_permission_allowed_for_editable_page(): void
    {
        $post = new WP_Post();
        $post->ID = 1;
        $post->post_type = 'page';
        $GLOBALS['__test_get_post'] = $post;
        $GLOBALS['__test_current_user_can'] = true;
        $result = Youpii_Gutenberg_Adapter::can_edit_document($this->request(1));
        $this->assertTrue($result);
    }

    public function test_get_route_is_readable_only(): void
    {
        $src = file_get_contents(dirname(__DIR__) . '/includes/class-youpii-gutenberg-adapter.php');
        $this->assertStringContainsString('WP_REST_Server::READABLE', $src);
        $this->assertStringContainsString("'/documents/(?P<id>\\d+)'", $src);
    }

    public function test_serialize_preview_declares_not_persisted(): void
    {
        $src = file_get_contents(dirname(__DIR__) . '/includes/class-youpii-gutenberg-adapter.php');
        $this->assertStringContainsString('serialize-preview', $src);
        $this->assertStringContainsString("'persisted' => false", $src);
        $this->assertStringNotContainsString('wp_update_post', $src);
        $this->assertStringNotContainsString('wp_insert_post', $src);
    }

    public function test_no_indirect_write_hooks_or_functions(): void
    {
        $src = file_get_contents(dirname(__DIR__) . '/includes/class-youpii-gutenberg-adapter.php');
        $forbidden = [
            "add_action('save_post",
            "add_action('wp_insert_post",
            "add_action('publish_",
            'wp_update_post',
            'wp_insert_post',
            'wp_publish_post',
            'wp_trash_post',
            'wp_delete_post',
            'update_post_meta',
        ];
        foreach ($forbidden as $needle) {
            $this->assertStringNotContainsString($needle, $src, "Found: $needle");
        }
    }
}
