<?php

if (!defined('ABSPATH')) {
    exit;
}

/**
 * Authenticated Gutenberg import and serialization preview.
 *
 * This adapter deliberately does not persist content. Writes require a separate
 * concurrency, validation and publication design.
 *
 * Limits are identical to the Python bridge:
 * - MAX_BLOCKS = 500
 * - MAX_DEPTH  = 32 (top-level list is depth 1)
 * - MAX_BYTES  = 5000000
 * - MAX_HTML   = 1000000 (per innerHTML)
 *
 * JSON Unicode: wp_json_encode() emits raw UTF-8 (JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES).
        // Common 5 Mo perimeter — same encoding and byte length as Python _canonical_json.
 * Python bridge uses the same encoding. Size checks use strlen() / UTF-8 byte length.
 */
final class Youpii_Gutenberg_Adapter
{
    private const NAMESPACE = 'youpii/v1';
    private const MAX_BLOCKS = 500;
    private const MAX_DEPTH = 32;
    private const MAX_BYTES = 5000000;
    private const MAX_HTML = 1000000;

    public static function register_routes(): void
    {
        register_rest_route(self::NAMESPACE, '/documents/(?P<id>\d+)', [
            'methods' => WP_REST_Server::READABLE,
            'callback' => [self::class, 'get_document'],
            'permission_callback' => [self::class, 'can_edit_document'],
        ]);

        register_rest_route(self::NAMESPACE, '/documents/(?P<id>\d+)/serialize-preview', [
            'methods' => WP_REST_Server::CREATABLE,
            'callback' => [self::class, 'serialize_preview'],
            'permission_callback' => [self::class, 'can_edit_document'],
            'args' => ['blocks' => ['required' => true, 'type' => 'array']],
        ]);
    }

    public static function can_edit_document(WP_REST_Request $request)
    {
        $post = get_post((int) $request['id']);
        if (!$post instanceof WP_Post || !in_array($post->post_type, ['page', 'post'], true)) {
            return new WP_Error('youpii_document_not_found', __('Document introuvable.', 'youpii-admin'), ['status' => 404]);
        }

        if (!current_user_can('edit_post', $post->ID)) {
            return new WP_Error('youpii_forbidden', __('Vous ne pouvez pas modifier ce document.', 'youpii-admin'), ['status' => 403]);
        }

        return true;
    }

    public static function get_document(WP_REST_Request $request)
    {
        $post = get_post((int) $request['id']);
        if (!$post instanceof WP_Post) {
            return new WP_Error('youpii_document_not_found', __('Document introuvable.', 'youpii-admin'), ['status' => 404]);
        }

        $blocks = parse_blocks($post->post_content);
        $validation = self::validate_blocks($blocks);
        if (is_wp_error($validation)) {
            return $validation;
        }

        $revisions = wp_get_post_revisions($post->ID, ['numberposts' => 1, 'orderby' => 'date', 'order' => 'DESC']);
        $revision_id = $revisions ? (int) array_key_first($revisions) : null;

        return rest_ensure_response([
            'schema_version' => '1.0',
            'document_id' => 'wp-' . $post->ID,
            'document_type' => $post->post_type,
            'metadata' => [
                'title' => get_the_title($post),
                'slug' => $post->post_name,
                'status' => $post->post_status,
                'excerpt' => $post->post_excerpt,
            ],
            'wordpress' => [
                'post_id' => (int) $post->ID,
                'modified_gmt' => mysql_to_rfc3339($post->post_modified_gmt),
                'revision_id' => $revision_id,
                'content_sha256' => hash('sha256', $post->post_content),
            ],
            // Blocks remain opaque; no HTML parsing or AI rewriting occurs here.
            'blocks' => $blocks,
        ]);
    }

    public static function serialize_preview(WP_REST_Request $request)
    {
        $blocks = $request->get_param('blocks');
        $validation = self::validate_blocks($blocks);
        if (is_wp_error($validation)) {
            return $validation;
        }

        $content = serialize_blocks($blocks);
        if (strlen($content) > self::MAX_BYTES) {
            return new WP_Error('youpii_document_too_large', __('Le contenu dépasse la taille autorisée.', 'youpii-admin'), ['status' => 413]);
        }

        return rest_ensure_response([
            'post_id' => (int) $request['id'],
            'serialized_content' => $content,
            'content_sha256' => hash('sha256', $content),
            'persisted' => false,
        ]);
    }

    /**
     * Resource-boundary validation only. This is not an HTML sanitizer.
     * Unknown Gutenberg keys are deliberately retained.
     * Counting and depth match the Python bridge exactly.
     */
    private static function validate_blocks($blocks)
    {
        if (!is_array($blocks)) {
            return new WP_Error('youpii_invalid_blocks', __('La liste de blocs est invalide.', 'youpii-admin'), ['status' => 400]);
        }

        $count = 0;
        $walk = static function ($items, $depth) use (&$walk, &$count) {
            if (!is_array($items)) {
                return new WP_Error('youpii_invalid_blocks', __('La structure des blocs est invalide.', 'youpii-admin'), ['status' => 400]);
            }

            foreach ($items as $block) {
                $count++;
                if ($count > self::MAX_BLOCKS || $depth > self::MAX_DEPTH) {
                    return new WP_Error('youpii_document_limits', __('Le document dépasse les limites de structure.', 'youpii-admin'), ['status' => 413]);
                }

                $required = ['blockName', 'attrs', 'innerBlocks', 'innerHTML', 'innerContent'];
                foreach ($required as $key) {
                    if (!is_array($block) || !array_key_exists($key, $block)) {
                        return new WP_Error('youpii_invalid_block', __('Un bloc Gutenberg possède une structure invalide.', 'youpii-admin'), ['status' => 400]);
                    }
                }

                if ((!is_string($block['blockName']) && $block['blockName'] !== null)
                    || !is_array($block['attrs'])
                    || !is_array($block['innerBlocks'])
                    || !is_string($block['innerHTML'])
                    || !is_array($block['innerContent'])
                ) {
                    return new WP_Error('youpii_invalid_block', __('Un bloc Gutenberg possède une structure invalide.', 'youpii-admin'), ['status' => 400]);
                }

                if (strlen($block['innerHTML']) > self::MAX_HTML) {
                    return new WP_Error('youpii_document_limits', __('Un bloc dépasse la taille HTML autorisée.', 'youpii-admin'), ['status' => 413]);
                }

                foreach ($block['innerContent'] as $fragment) {
                    if ($fragment !== null && !is_string($fragment)) {
                        return new WP_Error('youpii_invalid_block_content', __('Le contenu interne du bloc est invalide.', 'youpii-admin'), ['status' => 400]);
                    }
                }

                $nested = $walk($block['innerBlocks'], $depth + 1);
                if (is_wp_error($nested)) {
                    return $nested;
                }
            }

            return true;
        };

        $result = $walk($blocks, 1);
        if (is_wp_error($result)) {
            return $result;
        }

        $encoded = wp_json_encode($blocks);
        // Common 5 Mo perimeter — same encoding and byte length as Python _canonical_json.
        if (!is_string($encoded) || strlen($encoded) > self::MAX_BYTES) {
            return new WP_Error('youpii_document_too_large', __('Le document dépasse la taille autorisée.', 'youpii-admin'), ['status' => 413]);
        }

        return true;
    }
}
