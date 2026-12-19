<?php

if (!defined('ABSPATH')) {
    exit;
}

final class Youpii_Admin
{
    private const CAPABILITY = 'manage_youpii_site';
    private const MENU_SLUG = 'youpii-admin';

    private static ?self $instance = null;

    public static function instance(): self
    {
        if (self::$instance === null) {
            self::$instance = new self();
        }

        return self::$instance;
    }

    public static function activate(): void
    {
        foreach (['administrator', 'editor'] as $role_name) {
            $role = get_role($role_name);
            if ($role instanceof WP_Role) {
                $role->add_cap(self::CAPABILITY);
            }
        }
    }

    public static function deactivate(): void
    {
        // Keep the capability on roles: deactivation must not unexpectedly change
        // customer permissions if the plugin is temporarily disabled.
    }

    private function __construct()
    {
        add_action('admin_menu', [$this, 'register_menus'], 20);
        add_action('admin_enqueue_scripts', [$this, 'enqueue_assets']);
        add_action('admin_post_youpii_save_settings', [$this, 'save_settings']);
        add_action('admin_post_youpii_restore_revision', [$this, 'restore_revision']);
        add_action('admin_post_youpii_sso_start', [$this, 'start_sso']);
        add_action('admin_bar_menu', [$this, 'add_frontend_button'], 90);
        add_action('admin_menu', [$this, 'hide_native_menus_for_customer'], 999);
    }

    public function register_menus(): void
    {
        if (!current_user_can(self::CAPABILITY)) {
            return;
        }

        add_menu_page(
            __('Mon site', 'youpii-admin'),
            __('Mon site', 'youpii-admin'),
            self::CAPABILITY,
            self::MENU_SLUG,
            [$this, 'render_dashboard'],
            'dashicons-admin-customizer',
            2
        );

        add_submenu_page(self::MENU_SLUG, __('Vue d’ensemble', 'youpii-admin'), __('Vue d’ensemble', 'youpii-admin'), self::CAPABILITY, self::MENU_SLUG, [$this, 'render_dashboard']);
        add_submenu_page(self::MENU_SLUG, __('Pages', 'youpii-admin'), __('Pages', 'youpii-admin'), self::CAPABILITY, 'youpii-pages', [$this, 'render_pages']);
        add_submenu_page(self::MENU_SLUG, __('Médias', 'youpii-admin'), __('Médias', 'youpii-admin'), self::CAPABILITY, 'youpii-media', [$this, 'render_media']);
        add_submenu_page(self::MENU_SLUG, __('Historique', 'youpii-admin'), __('Historique', 'youpii-admin'), self::CAPABILITY, 'youpii-history', [$this, 'render_history']);
        add_submenu_page(self::MENU_SLUG, __('Réglages', 'youpii-admin'), __('Réglages', 'youpii-admin'), 'manage_options', 'youpii-settings', [$this, 'render_settings']);
        add_submenu_page(self::MENU_SLUG, __('Assistant Youpii', 'youpii-admin'), __('Assistant Youpii', 'youpii-admin'), self::CAPABILITY, 'youpii-assistant', [$this, 'render_assistant']);
    }

    public function enqueue_assets(string $hook): void
    {
        if (strpos($hook, 'youpii') === false) {
            return;
        }

        wp_enqueue_style('youpii-admin', YOUPII_ADMIN_URL . 'assets/admin.css', [], YOUPII_ADMIN_VERSION);
    }

    private function guard(string $capability = self::CAPABILITY): void
    {
        if (!current_user_can($capability)) {
            wp_die(esc_html__('Vous n’avez pas l’autorisation d’accéder à cette page.', 'youpii-admin'), 403);
        }
    }

    private function page_header(string $title, string $description = ''): void
    {
        echo '<div class="wrap youpii-wrap">';
        echo '<header class="youpii-header"><div><p class="youpii-eyebrow">YOUPII</p><h1>' . esc_html($title) . '</h1>';
        if ($description !== '') {
            echo '<p class="youpii-description">' . esc_html($description) . '</p>';
        }
        echo '</div><a class="button button-primary" href="' . esc_url(admin_url('admin.php?page=youpii-assistant')) . '">' . esc_html__('Modifier avec Youpii', 'youpii-admin') . '</a></header>';
    }

    private function page_footer(): void
    {
        echo '</div>';
    }

    public function render_dashboard(): void
    {
        $this->guard();
        $published = wp_count_posts('page');
        $media = wp_count_attachments();
        $site_name = get_bloginfo('name');
        $front_id = (int) get_option('page_on_front');
        $front_title = $front_id ? get_the_title($front_id) : __('Non définie', 'youpii-admin');

        $this->page_header(__('Bienvenue dans votre espace', 'youpii-admin'), __('Gérez les contenus essentiels de votre site depuis un seul endroit.', 'youpii-admin'));
        echo '<section class="youpii-grid">';
        $this->stat_card(__('Pages publiées', 'youpii-admin'), (string) ($published->publish ?? 0), __('Contenus visibles sur votre site', 'youpii-admin'), 'dashicons-admin-page');
        $this->stat_card(__('Brouillons', 'youpii-admin'), (string) ($published->draft ?? 0), __('Pages en préparation', 'youpii-admin'), 'dashicons-edit-page');
        $this->stat_card(__('Médias', 'youpii-admin'), (string) ($media->inherit ?? 0), __('Images et fichiers de votre bibliothèque', 'youpii-admin'), 'dashicons-format-image');
        echo '</section>';
        echo '<section class="youpii-panel"><h2>' . esc_html__('Votre site', 'youpii-admin') . '</h2><dl class="youpii-details">';
        echo '<div><dt>' . esc_html__('Nom du site', 'youpii-admin') . '</dt><dd>' . esc_html($site_name) . '</dd></div>';
        echo '<div><dt>' . esc_html__('Page d’accueil', 'youpii-admin') . '</dt><dd>' . esc_html($front_title) . '</dd></div>';
        echo '<div><dt>' . esc_html__('Adresse', 'youpii-admin') . '</dt><dd><a href="' . esc_url(home_url('/')) . '" target="_blank" rel="noopener noreferrer">' . esc_html(home_url('/')) . '</a></dd></div>';
        echo '</dl><p><a class="button" href="' . esc_url(admin_url('admin.php?page=youpii-settings')) . '">' . esc_html__('Modifier les réglages', 'youpii-admin') . '</a> <a class="button" href="' . esc_url(home_url('/')) . '" target="_blank" rel="noopener noreferrer">' . esc_html__('Voir le site', 'youpii-admin') . '</a></p></section>';
        echo '<section class="youpii-shortcuts">';
        $this->shortcut(__('Gérer les pages', 'youpii-admin'), __('Créer, modifier ou préparer vos pages.', 'youpii-admin'), 'youpii-pages', 'dashicons-admin-page');
        $this->shortcut(__('Bibliothèque de médias', 'youpii-admin'), __('Retrouver et ajouter vos images.', 'youpii-admin'), 'youpii-media', 'dashicons-format-image');
        $this->shortcut(__('Historique', 'youpii-admin'), __('Consulter les versions précédentes des pages.', 'youpii-admin'), 'youpii-history', 'dashicons-backup');
        echo '</section>';
        $this->page_footer();
    }

    private function stat_card(string $label, string $value, string $help, string $icon): void
    {
        echo '<article class="youpii-stat"><span class="dashicons ' . esc_attr($icon) . '"></span><p>' . esc_html($label) . '</p><strong>' . esc_html($value) . '</strong><small>' . esc_html($help) . '</small></article>';
    }

    private function shortcut(string $title, string $description, string $slug, string $icon): void
    {
        echo '<a class="youpii-shortcut" href="' . esc_url(admin_url('admin.php?page=' . $slug)) . '"><span class="dashicons ' . esc_attr($icon) . '"></span><span><strong>' . esc_html($title) . '</strong><small>' . esc_html($description) . '</small></span><span class="dashicons dashicons-arrow-right-alt2"></span></a>';
    }

    public function render_pages(): void
    {
        $this->guard();
        $query = new WP_Query([
            'post_type' => 'page',
            'post_status' => ['publish', 'draft', 'pending', 'private', 'future'],
            'posts_per_page' => 100,
            'orderby' => 'modified',
            'order' => 'DESC',
            'no_found_rows' => true,
        ]);

        $this->page_header(__('Pages de votre site', 'youpii-admin'), __('Modifiez les textes et les contenus avec l’éditeur WordPress.', 'youpii-admin'));
        echo '<section class="youpii-panel"><div class="youpii-panel-heading"><h2>' . esc_html__('Toutes les pages', 'youpii-admin') . '</h2><a class="button button-primary" href="' . esc_url(admin_url('post-new.php?post_type=page')) . '">' . esc_html__('Créer une page', 'youpii-admin') . '</a></div>';
        if (!$query->have_posts()) {
            echo '<p>' . esc_html__('Aucune page pour le moment.', 'youpii-admin') . '</p>';
        } else {
            echo '<div class="youpii-table-wrap"><table class="widefat striped"><thead><tr><th>' . esc_html__('Titre', 'youpii-admin') . '</th><th>' . esc_html__('État', 'youpii-admin') . '</th><th>' . esc_html__('Dernière modification', 'youpii-admin') . '</th><th>' . esc_html__('Actions', 'youpii-admin') . '</th></tr></thead><tbody>';
            foreach ($query->posts as $page) {
                $status = get_post_status_object($page->post_status);
                echo '<tr><td><strong>' . esc_html(get_the_title($page)) . '</strong><br><small>/' . esc_html($page->post_name) . '/</small></td>';
                echo '<td><span class="youpii-status">' . esc_html($status ? $status->label : $page->post_status) . '</span></td>';
                echo '<td>' . esc_html(get_the_modified_date('', $page)) . '</td><td><a href="' . esc_url(get_edit_post_link($page->ID, 'raw')) . '">' . esc_html__('Modifier', 'youpii-admin') . '</a>';
                if ($page->post_status === 'publish') {
                    echo ' · <a href="' . esc_url(get_permalink($page)) . '" target="_blank" rel="noopener noreferrer">' . esc_html__('Voir', 'youpii-admin') . '</a>';
                }
                echo '</td></tr>';
            }
            echo '</tbody></table></div>';
        }
        echo '</section>';
        wp_reset_postdata();
        $this->page_footer();
    }

    public function render_media(): void
    {
        $this->guard();
        $items = get_posts([
            'post_type' => 'attachment',
            'post_status' => 'inherit',
            'posts_per_page' => 60,
            'orderby' => 'date',
            'order' => 'DESC',
        ]);

        $this->page_header(__('Bibliothèque de médias', 'youpii-admin'), __('Les fichiers sont stockés dans la médiathèque de votre site WordPress.', 'youpii-admin'));
        echo '<section class="youpii-panel"><div class="youpii-panel-heading"><h2>' . esc_html__('Vos fichiers', 'youpii-admin') . '</h2><a class="button button-primary" href="' . esc_url(admin_url('media-new.php')) . '">' . esc_html__('Ajouter un média', 'youpii-admin') . '</a></div>';
        if (!$items) {
            echo '<p>' . esc_html__('Aucun média pour le moment.', 'youpii-admin') . '</p>';
        } else {
            echo '<div class="youpii-media-grid">';
            foreach ($items as $item) {
                $thumb = wp_get_attachment_image($item->ID, 'medium', false, ['loading' => 'lazy']);
                $url = get_edit_post_link($item->ID, 'raw');
                echo '<article class="youpii-media-item"><a href="' . esc_url($url) . '">' . ($thumb ?: '<span class="dashicons dashicons-media-default"></span>') . '</a><div><strong>' . esc_html(get_the_title($item)) . '</strong><small>' . esc_html(get_post_mime_type($item)) . '</small></div></article>';
            }
            echo '</div>';
        }
        echo '</section>';
        $this->page_footer();
    }

    public function render_history(): void
    {
        $this->guard();
        $pages = get_posts([
            'post_type' => 'page',
            'post_status' => ['publish', 'draft', 'private'],
            'posts_per_page' => 50,
            'orderby' => 'modified',
            'order' => 'DESC',
        ]);

        $this->page_header(__('Historique des pages', 'youpii-admin'), __('WordPress conserve les révisions lorsque cette fonctionnalité est activée pour une page.', 'youpii-admin'));
        echo '<section class="youpii-panel">';
        $found = false;
        foreach ($pages as $page) {
            $revisions = wp_get_post_revisions($page->ID, ['posts_per_page' => 10]);
            if (!$revisions) {
                continue;
            }
            $found = true;
            echo '<article class="youpii-history-item"><h3>' . esc_html(get_the_title($page)) . '</h3><ul>';
            foreach ($revisions as $revision) {
                $author = get_the_author_meta('display_name', (int) $revision->post_author);
                echo '<li><span>' . esc_html(get_date_from_gmt($revision->post_date_gmt, get_option('date_format') . ' ' . get_option('time_format'))) . ' · ' . esc_html($author) . '</span>';
                if (current_user_can('edit_post', $page->ID)) {
                    echo '<form method="post" action="' . esc_url(admin_url('admin-post.php')) . '" onsubmit="return confirm(' . esc_attr(wp_json_encode(__('Restaurer cette version ? La version actuelle restera disponible dans les révisions.', 'youpii-admin'))) . ');">';
                    echo '<input type="hidden" name="action" value="youpii_restore_revision"><input type="hidden" name="revision_id" value="' . esc_attr((string) $revision->ID) . '">';
                    wp_nonce_field('youpii_restore_revision_' . $revision->ID);
                    echo '<button class="button button-small" type="submit">' . esc_html__('Restaurer', 'youpii-admin') . '</button></form>';
                }
                echo '</li>';
            }
            echo '</ul></article>';
        }
        if (!$found) {
            echo '<p>' . esc_html__('Aucune révision disponible. Les révisions dépendent des réglages WordPress et du type de contenu.', 'youpii-admin') . '</p>';
        }
        echo '</section>';
        $this->page_footer();
    }

    public function restore_revision(): void
    {
        $revision_id = isset($_POST['revision_id']) ? absint($_POST['revision_id']) : 0;
        check_admin_referer('youpii_restore_revision_' . $revision_id);
        $this->guard();

        $revision = $revision_id ? wp_get_post_revision($revision_id) : false;
        if (!$revision || $revision->post_type !== 'revision') {
            wp_die(esc_html__('Révision introuvable.', 'youpii-admin'), 404);
        }

        $parent_id = (int) $revision->post_parent;
        if (get_post_type($parent_id) !== 'page' || !current_user_can('edit_post', $parent_id)) {
            wp_die(esc_html__('Vous ne pouvez pas restaurer cette page.', 'youpii-admin'), 403);
        }

        require_once ABSPATH . 'wp-admin/includes/revision.php';
        $restored = wp_restore_post_revision($revision_id);
        if (!$restored) {
            wp_die(esc_html__('La restauration a échoué.', 'youpii-admin'), 500);
        }

        wp_safe_redirect(add_query_arg(['page' => 'youpii-history', 'restored' => '1'], admin_url('admin.php')));
        exit;
    }

    public function render_settings(): void
    {
        $this->guard('manage_options');
        $pages = get_pages(['sort_column' => 'post_title', 'post_status' => 'publish']);
        $this->page_header(__('Réglages du site', 'youpii-admin'), __('Nom, description et page d’accueil de votre site.', 'youpii-admin'));
        if (isset($_GET['updated'])) {
            echo '<div class="notice notice-success is-dismissible"><p>' . esc_html__('Réglages enregistrés.', 'youpii-admin') . '</p></div>';
        }
        echo '<section class="youpii-panel"><form method="post" action="' . esc_url(admin_url('admin-post.php')) . '"><input type="hidden" name="action" value="youpii_save_settings">';
        wp_nonce_field('youpii_save_settings');
        echo '<p><label for="youpii_blogname"><strong>' . esc_html__('Nom du site', 'youpii-admin') . '</strong></label><input class="regular-text" id="youpii_blogname" name="blogname" value="' . esc_attr(get_option('blogname')) . '" required></p>';
        echo '<p><label for="youpii_blogdescription"><strong>' . esc_html__('Description', 'youpii-admin') . '</strong></label><input class="regular-text" id="youpii_blogdescription" name="blogdescription" value="' . esc_attr(get_option('blogdescription')) . '"></p>';
        echo '<p><label for="youpii_front_page"><strong>' . esc_html__('Page d’accueil', 'youpii-admin') . '</strong></label><select id="youpii_front_page" name="page_on_front"><option value="0">' . esc_html__('Les derniers articles', 'youpii-admin') . '</option>';
        foreach ($pages as $page) {
            echo '<option value="' . esc_attr((string) $page->ID) . '" ' . selected((int) get_option('page_on_front'), $page->ID, false) . '>' . esc_html(get_the_title($page)) . '</option>';
        }
        echo '</select></p><p><button class="button button-primary" type="submit">' . esc_html__('Enregistrer', 'youpii-admin') . '</button></p></form></section>';
        $this->page_footer();
    }

    public function save_settings(): void
    {
        check_admin_referer('youpii_save_settings');
        $this->guard('manage_options');

        $name = isset($_POST['blogname']) ? sanitize_text_field(wp_unslash($_POST['blogname'])) : '';
        $description = isset($_POST['blogdescription']) ? sanitize_text_field(wp_unslash($_POST['blogdescription'])) : '';
        $front_page = isset($_POST['page_on_front']) ? absint($_POST['page_on_front']) : 0;

        if ($name === '' || ($front_page && (get_post_type($front_page) !== 'page' || get_post_status($front_page) !== 'publish'))) {
            wp_die(esc_html__('Les réglages fournis ne sont pas valides.', 'youpii-admin'), 400);
        }

        update_option('blogname', $name);
        update_option('blogdescription', $description);
        update_option('show_on_front', $front_page ? 'page' : 'posts');
        update_option('page_on_front', $front_page);

        wp_safe_redirect(add_query_arg(['page' => 'youpii-settings', 'updated' => '1'], admin_url('admin.php')));
        exit;
    }

    public function render_assistant(): void
    {
        $this->guard();
        $this->page_header(__('Assistant Youpii', 'youpii-admin'), __('Modifiez votre site en décrivant simplement ce que vous souhaitez changer.', 'youpii-admin'));
        echo '<section class="youpii-panel youpii-assistant-panel"><span class="dashicons dashicons-format-chat"></span><h2>' . esc_html__('Connexion sécurisée à l’assistant', 'youpii-admin') . '</h2>';
        echo '<p>' . esc_html__('Connectez-vous à Youpii avec votre session WordPress actuelle. Un code signé, à usage unique et valable 60 secondes sera échangé avec le backend.', 'youpii-admin') . '</p>';
        echo '<form method="post" action="' . esc_url(admin_url('admin-post.php')) . '"><input type="hidden" name="action" value="youpii_sso_start">';
        wp_nonce_field('youpii_sso_start');
        echo '<p><label><input type="checkbox" name="privacy_consent" value="1" required> ' . esc_html__('J’ai lu la politique de confidentialité Youpii et j’accepte le traitement nécessaire à cette session.', 'youpii-admin') . '</label></p>';
        echo '<p><button class="button button-primary" type="submit">' . esc_html__('Ouvrir Youpii', 'youpii-admin') . '</button></p></form>';
        echo '<p class="description">' . esc_html__('Si la connexion échoue, vérifiez que ce site a été provisionné avec la version du backend prenant en charge le SSO.', 'youpii-admin') . '</p></section>';
        $this->page_footer();
    }

    private function is_valid_sso_api_url(string $url): bool
    {
        $scheme = wp_parse_url($url, PHP_URL_SCHEME);
        $host = strtolower((string) wp_parse_url($url, PHP_URL_HOST));
        if ($scheme === 'https') {
            return (bool) wp_http_validate_url($url);
        }

        // HTTP n'est toléré que pour un appel strictement local au backend du même VPS.
        return $scheme === 'http' && in_array($host, ['127.0.0.1', 'localhost', '::1'], true)
            && wp_parse_url($url, PHP_URL_USER) === null
            && wp_parse_url($url, PHP_URL_PASS) === null
            && wp_parse_url($url, PHP_URL_QUERY) === null
            && wp_parse_url($url, PHP_URL_FRAGMENT) === null;
    }

    public function start_sso(): void
    {
        check_admin_referer('youpii_sso_start');
        $this->guard();

        if (empty($_POST['privacy_consent'])) {
            wp_die(esc_html__('Le consentement est requis.', 'youpii-admin'), 400);
        }

        $site_id = (string) get_option('youpii_site_id', '');
        $secret = (string) get_option('youpii_admin_secret', '');
        $api_url = (string) get_option('youpii_sso_api_url', '');
        $chat_url = untrailingslashit((string) get_option('youpii_chat_url', ''));
        $chat_host = wp_parse_url($chat_url, PHP_URL_HOST);

        if (!preg_match('/^[a-z0-9][a-z0-9-]{0,63}$/', $site_id)
            || strlen($secret) < 40
            || !is_string($api_url)
            || !$this->is_valid_sso_api_url($api_url)
            || !wp_http_validate_url($chat_url)
            || wp_parse_url($chat_url, PHP_URL_SCHEME) !== 'https'
            || !$chat_host) {
            wp_die(esc_html__('La connexion sécurisée Youpii n’est pas configurée pour ce site.', 'youpii-admin'), 503);
        }

        $user_id = get_current_user_id();
        $timestamp = (string) time();
        $nonce = rtrim(strtr(base64_encode(random_bytes(32)), '+/', '-_'), '=');
        $consent = '1';
        $canonical = implode("\n", [$timestamp, $nonce, $site_id, (string) $user_id, $consent]);
        $signature = hash_hmac('sha256', $canonical, $secret);

        $response = wp_remote_post($api_url, [
            'timeout' => 10,
            'redirection' => 0,
            'sslverify' => true,
            'headers' => [
                'Content-Type' => 'application/json',
                'X-Youpii-Site-Id' => $site_id,
                'X-Youpii-Timestamp' => $timestamp,
                'X-Youpii-Nonce' => $nonce,
                'X-Youpii-Signature' => $signature,
            ],
            'body' => wp_json_encode(['wp_user_id' => $user_id, 'privacy_consent' => true]),
        ]);

        if (is_wp_error($response) || wp_remote_retrieve_response_code($response) !== 200) {
            wp_die(esc_html__('Youpii n’a pas pu vérifier cette installation. Réessayez plus tard.', 'youpii-admin'), 502);
        }

        $payload = json_decode(wp_remote_retrieve_body($response), true);
        $code = is_array($payload) ? (string) ($payload['code'] ?? '') : '';
        if (!preg_match('/^[A-Za-z0-9_-]{40,128}$/', $code)) {
            wp_die(esc_html__('Réponse SSO invalide.', 'youpii-admin'), 502);
        }

        // Destination construite uniquement depuis une URL HTTPS configurée par le provisioning.
        $destination = $chat_url . '/#sso=' . rawurlencode($code);
        wp_redirect($destination, 302, 'Youpii');
        exit;
    }

    public function add_frontend_button(WP_Admin_Bar $bar): void
    {
        if (is_admin() || !is_user_logged_in() || !current_user_can(self::CAPABILITY)) {
            return;
        }

        $bar->add_node([
            'id' => 'youpii-edit-site',
            'title' => '<span class="ab-icon dashicons dashicons-format-chat"></span><span class="ab-label">' . esc_html__('Modifier avec Youpii', 'youpii-admin') . '</span>',
            'href' => admin_url('admin.php?page=youpii-assistant'),
            'meta' => ['class' => 'youpii-admin-bar'],
        ]);
    }

    public function hide_native_menus_for_customer(): void
    {
        if (!current_user_can(self::CAPABILITY) || current_user_can('manage_options')) {
            return;
        }

        // This is a simplified navigation layer, not an authorization boundary.
        // WordPress capabilities continue to protect every native admin endpoint.
        remove_menu_page('edit.php');
        remove_menu_page('upload.php');
        remove_menu_page('edit.php?post_type=page');
        remove_menu_page('edit-comments.php');
        remove_menu_page('themes.php');
        remove_menu_page('plugins.php');
        remove_menu_page('users.php');
        remove_menu_page('tools.php');
        remove_menu_page('options-general.php');
        remove_menu_page('profile.php');
    }
}
