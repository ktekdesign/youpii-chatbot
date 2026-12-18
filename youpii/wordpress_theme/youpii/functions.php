<?php
/**
 * Thème Youpi : fonctions du thème (styles, polices, formulaire de contact, bouton WhatsApp).
 * Les pages, l'en-tête et le pied de page sont écrits par Youpi au moment de la publication.
 */

if (!defined('ABSPATH')) {
    exit;
}

define('YOUPII_THEME_VERSION', '0.4.10');

// L'ancienne extension « Youpi Passerelle » fait double emploi avec ce thème :
// on la désactive pour éviter deux formulaires et deux boutons WhatsApp.
add_action('admin_init', function () {
    if (function_exists('deactivate_plugins') && is_plugin_active('youpii-passerelle/youpii-passerelle.php')) {
        deactivate_plugins('youpii-passerelle/youpii-passerelle.php');
    }
});

// Polices Google par ambiance (mêmes valeurs que youpii/render.py).
const YOUPII_THEME_FONTS = [
    'moderne'    => 'family=Poppins:wght@400;600;700;800',
    'classique'  => 'family=Playfair+Display:wght@600;700;800&family=Source+Sans+3:wght@400;600;700',
    'chaleureux' => 'family=Nunito:wght@400;600;700;800',
];

// Réglages écrits par Youpi au moment de la publication (API REST /wp/v2/settings).
add_action('init', function () {
    register_setting('general', 'youpii_whatsapp', [
        'type' => 'string',
        'default' => '',
        'show_in_rest' => true,
        'sanitize_callback' => function ($value) {
            return preg_replace('/\D/', '', (string) $value);
        },
    ]);
    register_setting('general', 'youpii_ambiance', [
        'type' => 'string',
        'default' => 'moderne',
        'show_in_rest' => true,
        'sanitize_callback' => function ($value) {
            return array_key_exists($value, YOUPII_THEME_FONTS) ? $value : 'moderne';
        },
    ]);
    // Paramètres du lien Google Fonts choisis par Youpi (ex. family=Lora:wght@400;700&family=Inter:wght@400;600).
    register_setting('general', 'youpii_fonts', [
        'type' => 'string',
        'default' => '',
        'show_in_rest' => true,
        'sanitize_callback' => function ($value) {
            $value = (string) $value;
            return preg_match('/^[A-Za-z0-9+:;@&=,.]{0,300}$/', $value) ? $value : '';
        },
    ]);
    // Données SEO écrites par Youpi (JSON) : type, nom, description, coordonnées, photo.
    register_setting('general', 'youpii_seo', [
        'type' => 'string',
        'default' => '',
        'show_in_rest' => true,
        'sanitize_callback' => function ($value) {
            $data = json_decode((string) $value, true);
            if (!is_array($data)) {
                return '';
            }
            $clean = [];
            foreach (['type', 'name', 'description', 'telephone', 'email', 'address'] as $key) {
                if (isset($data[$key]) && is_string($data[$key])) {
                    $clean[$key] = sanitize_text_field($data[$key]);
                }
            }
            if (isset($data['image']) && is_string($data['image'])) {
                $clean['image'] = esc_url_raw($data['image']);
            }
            return wp_json_encode($clean);
        },
    ]);
    // Description des pages (meta description) : l'extrait de la page.
    add_post_type_support('page', 'excerpt');
    register_setting('general', 'youpii_email_contact', [
        'type' => 'string',
        'default' => '',
        'show_in_rest' => true,
        'sanitize_callback' => 'sanitize_email',
    ]);

    // Les messages du formulaire sont gardés dans l'administration,
    // pour ne rien perdre si l'e-mail ne part pas.
    register_post_type('youpii_message', [
        'labels' => [
            'name' => youpii_theme_t('messages'),
            'singular_name' => youpii_theme_t('message'),
        ],
        'public' => false,
        'show_ui' => true,
        'menu_icon' => 'dashicons-email-alt',
        'capability_type' => 'post',
        'capabilities' => ['create_posts' => 'do_not_allow'],
        'map_meta_cap' => true,
        'supports' => ['title', 'editor'],
    ]);
});

// Feuille de style Youpi et polices, sur le site et dans l'éditeur.
add_action('enqueue_block_assets', function () {
    $family = get_option('youpii_fonts', '');
    if ($family === '') {
        $ambiance = get_option('youpii_ambiance', 'moderne');
        $family = YOUPII_THEME_FONTS[$ambiance] ?? YOUPII_THEME_FONTS['moderne'];
    }
    wp_enqueue_style('youpii-fonts', 'https://fonts.googleapis.com/css2?' . $family . '&display=swap', [], null);
    wp_enqueue_style('youpii', get_theme_file_uri('assets/youpii.css'), [], YOUPII_THEME_VERSION);
});

// Textes du thème dans la langue du site (français, anglais, portugais).
function youpii_theme_t($key) {
    static $texts = [
        'fr' => ['messages' => 'Messages reçus', 'message' => 'Message reçu', 'whatsapp' => 'Écrire sur WhatsApp',
                 'sujet' => '[%s] Nouveau message de %s', 'nom' => 'Nom', 'tel' => 'Téléphone', 'email' => 'E-mail',
                 'cookies' => 'Ce site utilise des cookies de mesure d\'audience et de publicité (Meta, Google, TikTok).',
                 'accepter' => 'Accepter', 'refuser' => 'Refuser'],
        'en' => ['messages' => 'Messages received', 'message' => 'Message received', 'whatsapp' => 'Chat on WhatsApp',
                 'sujet' => '[%s] New message from %s', 'nom' => 'Name', 'tel' => 'Phone', 'email' => 'Email',
                 'cookies' => 'This site uses analytics and advertising cookies (Meta, Google, TikTok).',
                 'accepter' => 'Accept', 'refuser' => 'Decline'],
        'pt' => ['messages' => 'Mensagens recebidas', 'message' => 'Mensagem recebida', 'whatsapp' => 'Escrever no WhatsApp',
                 'sujet' => '[%s] Nova mensagem de %s', 'nom' => 'Nome', 'tel' => 'Telefone', 'email' => 'E-mail',
                 'cookies' => 'Este site utiliza cookies de medição de audiência e de publicidade (Meta, Google, TikTok).',
                 'accepter' => 'Aceitar', 'refuser' => 'Recusar'],
        'pt_BR' => ['messages' => 'Mensagens recebidas', 'message' => 'Mensagem recebida', 'whatsapp' => 'Fale no WhatsApp',
                 'sujet' => '[%s] Nova mensagem de %s', 'nom' => 'Nome', 'tel' => 'Telefone', 'email' => 'E-mail',
                 'cookies' => 'Este site usa cookies de medição de audiência e de publicidade (Meta, Google, TikTok).',
                 'accepter' => 'Aceitar', 'refuser' => 'Recusar'],
    ];
    $locale = function_exists('get_locale') ? get_locale() : 'fr_FR';
    $lang = $locale === 'pt_BR' ? 'pt_BR' : substr($locale, 0, 2);
    $set = isset($texts[$lang]) ? $texts[$lang] : $texts['fr'];
    return $set[$key];
}

// Bouton WhatsApp flottant, sur toutes les pages.
add_action('wp_footer', function () {
    $number = get_option('youpii_whatsapp', '');
    if (!$number) {
        return;
    }
    printf(
        '<a class="yp-wa" href="%s" target="_blank" rel="noopener" aria-label="%s">%s</a>',
        esc_url('https://wa.me/' . $number),
        esc_attr(youpii_theme_t('whatsapp')),
        youpii_theme_chat_icon()
    );
});

function youpii_theme_chat_icon() {
    return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2zm0 18.2c-1.5 0-3-.4-4.2-1.1l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8s-.4-.1-.6.1l-.8 1c-.1.2-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.2-.4.2-.4.7-1.3.1-.2 0-.3 0-.4l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.3 3 3 0 0 0-.9 2.2 5.2 5.2 0 0 0 1.1 2.8 11.9 11.9 0 0 0 4.6 4c1.7.7 2.3.8 3.2.6.5-.1 1.5-.6 1.7-1.2s.2-1.1.1-1.2l-.5-.3z"/></svg>';
}

// Formulaire de contact : reçoit le formulaire (sans JavaScript), envoie un e-mail,
// garde une copie, puis renvoie le visiteur sur la page avec un message.
add_action('rest_api_init', function () {
    register_rest_route('youpii/v1', '/contact', [
        'methods' => 'POST',
        'permission_callback' => '__return_true',
        'callback' => 'youpii_theme_contact',
    ]);
});

function youpii_theme_redirect($url) {
    $response = new WP_REST_Response(null, 303);
    $response->header('Location', $url);
    return $response;
}

function youpii_theme_contact(WP_REST_Request $request) {
    $path = wp_parse_url((string) $request->get_param('retour'), PHP_URL_PATH);
    $back = home_url(is_string($path) && $path !== '' ? $path : '/');

    // Piège à robots : ce champ est caché aux humains.
    if ((string) $request->get_param('site_web') !== '') {
        return youpii_theme_redirect($back . '#yp-envoye');
    }

    $nom = sanitize_text_field((string) $request->get_param('nom'));
    $tel = sanitize_text_field((string) $request->get_param('telephone'));
    $email = sanitize_email((string) $request->get_param('email'));
    $message = sanitize_textarea_field((string) $request->get_param('message'));
    if ($nom === '' || $message === '' || ($tel === '' && $email === '')) {
        return youpii_theme_redirect($back . '#yp-erreur');
    }

    // Au plus 5 messages par heure depuis une même adresse.
    $key = 'youpii_rl_' . md5(youpii_theme_client_ip());
    $count = (int) get_transient($key);
    if ($count >= 5) {
        return youpii_theme_redirect($back . '#yp-erreur');
    }
    set_transient($key, $count + 1, HOUR_IN_SECONDS);

    $site = wp_specialchars_decode(get_bloginfo('name'), ENT_QUOTES);
    $subject = sprintf(youpii_theme_t('sujet'), $site, $nom);
    $body = youpii_theme_t('nom') . " : $nom\n" . youpii_theme_t('tel') . " : $tel\n"
        . youpii_theme_t('email') . " : $email\n\n$message\n";

    wp_insert_post([
        'post_type' => 'youpii_message',
        'post_status' => 'private',
        'post_title' => $subject,
        'post_content' => $body,
    ]);

    $to = get_option('youpii_email_contact') ?: get_option('admin_email');
    $headers = $email ? ['Reply-To: ' . $email] : [];
    wp_mail($to, $subject, $body, $headers);

    // Conversion « prospect » pour les pixels : même identifiant côté navigateur (cookie lu par
    // assets/suivi.js sur la page de retour) et côté serveur (API Conversions), pour dédoublonner.
    $response = youpii_theme_redirect($back . '#yp-envoye');
    if (youpii_theme_suivi_actif()) {
        $event_id = 'yp' . wp_generate_password(14, false, false);
        $response->header('Set-Cookie', 'yp_lead=' . $event_id . '; Path=/; Max-Age=120; SameSite=Lax; Secure');
        if ((string) $request->get_param('yp_ok') === '1' || !youpii_theme_suivi()['bandeau']) {
            youpii_theme_server_lead($event_id, $email, $tel, $back);
        }
    }
    return $response;
}

/* ---------------------------------------------------------------------------------------
 * Cache Cloudflare : les pages sont gardées longtemps en cache. Quand le client modifie son
 * site dans l'admin (page, menu, éditeur de site, réglages), on demande à Youpi de vider le
 * cache du site. Une seule demande par chargement de page, envoyée à la fin.
 * ------------------------------------------------------------------------------------- */
function youpii_theme_purge_soon()
{
    static $queued = false;
    if ($queued || !get_option('youpii_purge_url') || !get_option('youpii_purge_key')) {
        return;
    }
    $queued = true;
    add_action('shutdown', 'youpii_theme_purge_send');
}

function youpii_theme_purge_send()
{
    // La réponse est d'abord envoyée au navigateur : le client n'attend pas.
    if (function_exists('fastcgi_finish_request')) {
        fastcgi_finish_request();
    }
    $ts = (string) time();
    wp_remote_post(get_option('youpii_purge_url'), [
        'timeout' => 3,
        'headers' => ['Content-Type' => 'application/json'],
        'body' => wp_json_encode([
            'ts' => $ts,
            'sig' => hash_hmac('sha256', $ts, (string) get_option('youpii_purge_key')),
        ]),
    ]);
}

add_action('save_post', function ($post_id, $post) {
    if (wp_is_post_revision($post_id) || wp_is_post_autosave($post_id)) {
        return;
    }
    // Messages du formulaire de contact et brouillons automatiques : rien ne change sur le site.
    if (in_array($post->post_type, ['youpii_message', 'customize_changeset', 'oembed_cache', 'user_request'], true)
        || $post->post_status === 'auto-draft') {
        return;
    }
    youpii_theme_purge_soon();
}, 10, 2);

foreach (['deleted_post', 'trashed_post', 'untrashed_post', 'wp_update_nav_menu', 'customize_save_after',
          'switch_theme', 'edited_term', 'created_term', 'delete_term', 'activated_plugin', 'deactivated_plugin',
          'upgrader_process_complete', 'update_option_blogname', 'update_option_blogdescription',
          'update_option_site_icon', 'update_option_show_on_front', 'update_option_page_on_front',
          'update_option_permalink_structure'] as $youpii_hook) {
    add_action($youpii_hook, 'youpii_theme_purge_soon');
}
unset($youpii_hook);

/* ---------------------------------------------------------------------------------------
 * Référencement (SEO) : description, Open Graph (partage WhatsApp, Facebook), données
 * structurées schema.org, pas d'indexation des recherches et des pages introuvables.
 * Le titre (<title>), l'adresse canonique et le plan du site (wp-sitemap.xml) viennent de
 * WordPress. Désactivé si une extension SEO (Yoast, Rank Math, SEOPress...) est active.
 * ------------------------------------------------------------------------------------- */
function youpii_theme_seo_plugin_active()
{
    return defined('WPSEO_VERSION') || defined('RANK_MATH_VERSION') || defined('SEOPRESS_VERSION')
        || defined('AIOSEO_VERSION') || class_exists('The_SEO_Framework\\Load');
}

function youpii_theme_seo_data()
{
    $data = json_decode((string) get_option('youpii_seo'), true);
    return is_array($data) ? $data : [];
}

function youpii_theme_clip($text, $max = 158)
{
    $text = trim(preg_replace('/\s+/u', ' ', wp_strip_all_tags((string) $text)));
    if (function_exists('mb_strlen') && mb_strlen($text) > $max) {
        $cut = mb_substr($text, 0, $max - 1);
        $space = mb_strrpos($cut, ' ');
        return rtrim($space > 80 ? mb_substr($cut, 0, $space) : $cut, " ,.;:") . '…';
    }
    return $text;
}

function youpii_theme_description()
{
    $seo = youpii_theme_seo_data();
    $text = '';
    if (is_singular()) {
        $post = get_queried_object();
        if ($post && has_excerpt($post)) {
            $text = $post->post_excerpt;
        } elseif (is_front_page() && !empty($seo['description'])) {
            $text = $seo['description'];
        } elseif ($post) {
            $text = strip_shortcodes($post->post_content);
        }
    } elseif (is_category() || is_tag() || is_tax()) {
        $text = term_description();
    }
    if (trim(wp_strip_all_tags((string) $text)) === '') {
        $text = !empty($seo['description']) ? $seo['description'] : get_bloginfo('description');
    }
    return youpii_theme_clip($text);
}

function youpii_theme_current_url()
{
    if (is_singular()) {
        $url = wp_get_canonical_url();
        if ($url) {
            return $url;
        }
    }
    global $wp;
    return home_url(user_trailingslashit(isset($wp->request) ? $wp->request : ''));
}

add_action('wp_head', function () {
    if (youpii_theme_seo_plugin_active()) {
        return;
    }
    $seo = youpii_theme_seo_data();
    $description = youpii_theme_description();
    $title = wp_get_document_title();
    $image = '';
    if (is_singular() && has_post_thumbnail()) {
        $image = get_the_post_thumbnail_url(get_queried_object_id(), 'large');
    }
    if (!$image && !empty($seo['image'])) {
        $image = $seo['image'];
    }
    $is_post = is_singular('post');

    if ($description !== '') {
        echo '<meta name="description" content="' . esc_attr($description) . '">' . "\n";
    }
    $og = [
        'og:type' => $is_post ? 'article' : 'website',
        'og:site_name' => get_bloginfo('name'),
        'og:title' => $title,
        'og:description' => $description,
        'og:url' => youpii_theme_current_url(),
        'og:locale' => get_locale(),
        'og:image' => $image,
    ];
    foreach ($og as $property => $content) {
        if ($content) {
            echo '<meta property="' . esc_attr($property) . '" content="' . esc_attr($content) . '">' . "\n";
        }
    }
    echo '<meta name="twitter:card" content="' . ($image ? 'summary_large_image' : 'summary') . '">' . "\n";

    // Données structurées schema.org (JSON-LD).
    $organization = [
        '@type' => (isset($seo['type']) && $seo['type'] === 'LocalBusiness') ? 'LocalBusiness' : 'Organization',
        '@id' => home_url('/#organisation'),
        'name' => !empty($seo['name']) ? $seo['name'] : get_bloginfo('name'),
        'url' => home_url('/'),
    ];
    foreach (['description', 'telephone', 'email', 'image'] as $key) {
        if (!empty($seo[$key])) {
            $organization[$key] = $seo[$key];
        }
    }
    if (!empty($seo['address'])) {
        $organization['address'] = ['@type' => 'PostalAddress', 'streetAddress' => $seo['address']];
    }
    $graph = [];
    if (is_front_page()) {
        $graph[] = $organization;
        $graph[] = [
            '@type' => 'WebSite',
            '@id' => home_url('/#site'),
            'url' => home_url('/'),
            'name' => get_bloginfo('name'),
            'inLanguage' => get_bloginfo('language'),
            'publisher' => ['@id' => home_url('/#organisation')],
        ];
    } elseif ($is_post) {
        $article = [
            '@type' => 'BlogPosting',
            'headline' => get_the_title(),
            'datePublished' => get_the_date('c'),
            'dateModified' => get_the_modified_date('c'),
            'mainEntityOfPage' => youpii_theme_current_url(),
            'inLanguage' => get_bloginfo('language'),
            'author' => ['@type' => 'Organization', 'name' => $organization['name']],
            'publisher' => $organization,
        ];
        if ($description !== '') {
            $article['description'] = $description;
        }
        if ($image) {
            $article['image'] = $image;
        }
        $graph[] = $article;
    }
    if ($graph) {
        echo '<script type="application/ld+json">'
            . wp_json_encode(['@context' => 'https://schema.org', '@graph' => $graph],
                JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP)
            . '</script>' . "\n";
    }
}, 2);

// Recherches et pages introuvables : pas d'indexation (contenu sans valeur pour Google).
add_filter('wp_robots', function ($robots) {
    if (is_search() || is_404()) {
        $robots['noindex'] = true;
        $robots['follow'] = true;
    }
    return $robots;
});

/* ---------------------------------------------------------------------------------------
 * Adresse IP du visiteur. Derrière Cloudflare, REMOTE_ADDR est celle de Cloudflare (la même
 * pour beaucoup de visiteurs) : on lit alors CF-Connecting-IP, mais seulement si la requête
 * vient vraiment de Cloudflare (sinon n'importe qui pourrait inventer cet en-tête).
 * ------------------------------------------------------------------------------------- */
const YOUPII_CLOUDFLARE_IPS = [
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22', '141.101.64.0/18',
    '108.162.192.0/18', '190.93.240.0/20', '188.114.96.0/20', '197.234.240.0/22', '198.41.128.0/17',
    '162.158.0.0/15', '104.16.0.0/13', '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22',
    '2400:cb00::/32', '2606:4700::/32', '2803:f800::/32', '2405:b500::/32', '2405:8100::/32',
    '2a06:98c0::/29', '2c0f:f248::/32',
];

function youpii_theme_ip_in_range($ip, $cidr)
{
    list($subnet, $bits) = explode('/', $cidr);
    $ip_bin = @inet_pton($ip);
    $net_bin = @inet_pton($subnet);
    if ($ip_bin === false || $net_bin === false || strlen($ip_bin) !== strlen($net_bin)) {
        return false;
    }
    $bits = (int) $bits;
    $bytes = intdiv($bits, 8);
    if (substr($ip_bin, 0, $bytes) !== substr($net_bin, 0, $bytes)) {
        return false;
    }
    $rest = $bits % 8;
    if ($rest === 0) {
        return true;
    }
    $mask = chr((0xFF << (8 - $rest)) & 0xFF);
    return (($ip_bin[$bytes] & $mask) === ($net_bin[$bytes] & $mask));
}

function youpii_theme_client_ip()
{
    $remote = isset($_SERVER['REMOTE_ADDR']) ? (string) $_SERVER['REMOTE_ADDR'] : '';
    $forwarded = isset($_SERVER['HTTP_CF_CONNECTING_IP']) ? trim((string) $_SERVER['HTTP_CF_CONNECTING_IP']) : '';
    if ($forwarded !== '' && filter_var($forwarded, FILTER_VALIDATE_IP)) {
        foreach (YOUPII_CLOUDFLARE_IPS as $range) {
            if (youpii_theme_ip_in_range($remote, $range)) {
                return $forwarded;
            }
        }
    }
    return $remote;
}


/* ---------------------------------------------------------------------------------------
 * Publicité : pixels Meta, Google Analytics 4, Google Ads, TikTok et Google Tag Manager.
 * Identifiants écrits par Youpi (réglage youpii_suivi, JSON) ou par le client dans
 * Réglages > Publicité. Chargés dans le navigateur (après accord du visiteur si le bandeau est
 * actif), avec les événements utiles aux campagnes :
 *  - prospect (formulaire envoyé) : Meta Lead, GA4 generate_lead, conversion Google Ads,
 *    TikTok SubmitForm, et en double côté serveur (API Conversions Meta, Events API TikTok)
 *    quand le client a mis ses jetons (jamais demandés dans le chat) ;
 *  - contact (clic WhatsApp, téléphone, e-mail) : Meta Contact, GA4 contact, TikTok Contact.
 * Les pages restent en cache Cloudflare : rien n'est envoyé par le serveur à l'affichage.
 * ------------------------------------------------------------------------------------- */

define('YOUPII_GRAPH_VERSION', 'v26.0');

const YOUPII_SUIVI_FORMATS = [
    'meta_pixel' => '/^[0-9]{10,20}$/',
    'google_analytics' => '/^G-[A-Z0-9]{4,16}$/',
    'google_ads' => '/^AW-[0-9]{6,15}$/',
    'google_ads_conversion' => '/^[A-Za-z0-9_-]{4,40}$/',
    'tiktok_pixel' => '/^[A-Z0-9]{15,25}$/',
    'google_tag_manager' => '/^GTM-[A-Z0-9]{4,10}$/',
];

function youpii_theme_suivi_clean($value, $bandeau_absent = true)
{
    if (is_string($value)) {
        $value = json_decode($value, true);
    }
    $value = is_array($value) ? $value : [];
    $clean = [];
    foreach (YOUPII_SUIVI_FORMATS as $key => $pattern) {
        $v = isset($value[$key]) ? preg_replace('/\s+/', '', (string) $value[$key]) : '';
        if ($key !== 'google_ads_conversion') {
            $v = strtoupper($v);
        }
        $clean[$key] = preg_match($pattern, $v) ? $v : '';
    }
    // Bandeau actif par défaut ; dans le formulaire de l'admin, une case décochée n'est pas envoyée.
    $clean['bandeau'] = array_key_exists('bandeau', $value) ? !empty($value['bandeau']) : $bandeau_absent;
    return $clean;
}

function youpii_theme_suivi()
{
    return youpii_theme_suivi_clean(get_option('youpii_suivi', ''));
}

function youpii_theme_suivi_actif()
{
    $s = youpii_theme_suivi();
    return $s['meta_pixel'] || $s['google_analytics'] || $s['google_ads'] || $s['tiktok_pixel'] || $s['google_tag_manager'];
}

function youpii_theme_token_clean($value)
{
    $value = trim((string) $value);
    return preg_match('/^[A-Za-z0-9_.\-]{0,512}$/', $value) ? $value : '';
}

add_action('init', function () {
    register_setting('youpii_suivi', 'youpii_suivi', [
        'type' => 'string',
        'default' => '',
        'show_in_rest' => true,
        'sanitize_callback' => function ($value) {
            return wp_json_encode(youpii_theme_suivi_clean($value, !is_array($value)));
        },
    ]);
    // Jetons secrets : jamais exposés par l'API REST, jamais réaffichés. Champ laissé vide = inchangé.
    foreach (['youpii_meta_capi_token', 'youpii_tiktok_events_token'] as $name) {
        register_setting('youpii_suivi', $name, [
            'type' => 'string',
            'default' => '',
            'show_in_rest' => false,
            'sanitize_callback' => function ($value) use ($name) {
                if (isset($_POST['yp_effacer_' . $name])) {
                    return '';
                }
                $value = youpii_theme_token_clean($value);
                return $value === '' ? (string) get_option($name, '') : $value;
            },
        ]);
    }
});

// Réglages > Publicité : le client y met ou change ses identifiants et ses jetons.
add_action('admin_menu', function () {
    add_options_page('Publicité', 'Publicité', 'manage_options', 'youpii-publicite', 'youpii_theme_suivi_page');
});

function youpii_theme_suivi_page()
{
    if (!current_user_can('manage_options')) {
        return;
    }
    $s = youpii_theme_suivi();
    $labels = [
        'meta_pixel' => ['Pixel Meta (Facebook, Instagram)', '123456789012345'],
        'google_analytics' => ['Google Analytics 4', 'G-AB12CD34EF'],
        'google_ads' => ['Google Ads', 'AW-123456789'],
        'google_ads_conversion' => ['Étiquette de conversion Google Ads (formulaire)', 'AbC-D_efG'],
        'tiktok_pixel' => ['Pixel TikTok', 'C9ABCDEF0123456789AB'],
        'google_tag_manager' => ['Google Tag Manager', 'GTM-AB12CD'],
    ];
    echo '<div class="wrap"><h1>Publicité</h1>';
    echo '<p>Votre site mesure les visites et les contacts (formulaire, WhatsApp, appels, e-mails) pour vos campagnes.</p>';
    echo '<form method="post" action="options.php">';
    settings_fields('youpii_suivi');
    echo '<table class="form-table" role="presentation">';
    foreach ($labels as $key => $label) {
        printf('<tr><th scope="row"><label for="yp-%1$s">%2$s</label></th><td><input type="text" class="regular-text" id="yp-%1$s" name="youpii_suivi[%1$s]" value="%3$s" placeholder="%4$s"></td></tr>',
            esc_attr($key), esc_html($label[0]), esc_attr($s[$key]), esc_attr($label[1]));
    }
    printf('<tr><th scope="row">Bandeau de consentement</th><td><label><input type="checkbox" name="youpii_suivi[bandeau]" value="1" %s> Demander l\'accord des visiteurs avant de charger les pixels</label></td></tr>',
        checked($s['bandeau'], true, false));
    foreach (['youpii_meta_capi_token' => 'Jeton API Conversions Meta (facultatif)', 'youpii_tiktok_events_token' => 'Jeton Events API TikTok (facultatif)'] as $name => $label) {
        $set = get_option($name, '') !== '';
        printf('<tr><th scope="row"><label for="%1$s">%2$s</label></th><td><input type="password" autocomplete="off" class="regular-text" id="%1$s" name="%1$s" value="" placeholder="%3$s">%4$s</td></tr>',
            esc_attr($name), esc_html($label), $set ? '•••••• (enregistré, laisser vide pour le garder)' : '',
            $set ? ' <label><input type="checkbox" name="yp_effacer_' . esc_attr($name) . '" value="1"> effacer</label>' : '');
    }
    echo '</table>';
    submit_button();
    echo '</form></div>';
}

// Après un changement de réglage, le cache des pages doit être vidé (les pixels sont dans la page).
add_action('update_option_youpii_suivi', 'youpii_theme_purge_soon');

add_action('wp_enqueue_scripts', function () {
    if (!youpii_theme_suivi_actif() || is_user_logged_in()) {
        return;  // pas de mesure des visites de l'administrateur
    }
    $s = youpii_theme_suivi();
    $s['textes'] = [
        'cookies' => youpii_theme_t('cookies'),
        'accepter' => youpii_theme_t('accepter'),
        'refuser' => youpii_theme_t('refuser'),
    ];
    wp_enqueue_script('youpii-suivi', get_theme_file_uri('assets/suivi.js'), [], YOUPII_THEME_VERSION, ['in_footer' => true]);
    wp_add_inline_script('youpii-suivi', 'window.YOUPII_SUIVI=' . wp_json_encode($s, JSON_HEX_TAG | JSON_HEX_AMP) . ';', 'before');
});

function youpii_theme_server_lead($event_id, $email, $tel, $url)
{
    $s = youpii_theme_suivi();
    $ip = youpii_theme_client_ip();
    $ua = isset($_SERVER['HTTP_USER_AGENT']) ? substr((string) $_SERVER['HTTP_USER_AGENT'], 0, 400) : '';
    $em = $email ? hash('sha256', strtolower(trim($email))) : '';
    $digits = preg_replace('/\D/', '', (string) $tel);
    $ph = $digits ? hash('sha256', $digits) : '';
    $meta_token = (string) get_option('youpii_meta_capi_token', '');
    if ($s['meta_pixel'] && $meta_token) {
        $user = array_filter([
            'em' => $em ? [$em] : null, 'ph' => $ph ? [$ph] : null,
            'client_ip_address' => $ip, 'client_user_agent' => $ua,
        ]);
        wp_remote_post('https://graph.facebook.com/' . YOUPII_GRAPH_VERSION . '/' . $s['meta_pixel'] . '/events', [
            'blocking' => false,
            'timeout' => 3,
            'body' => [
                'access_token' => $meta_token,
                'data' => wp_json_encode([[
                    'event_name' => 'Lead', 'event_time' => time(), 'event_id' => $event_id,
                    'action_source' => 'website', 'event_source_url' => $url, 'user_data' => $user,
                ]]),
            ],
        ]);
    }
    $tiktok_token = (string) get_option('youpii_tiktok_events_token', '');
    if ($s['tiktok_pixel'] && $tiktok_token) {
        wp_remote_post('https://business-api.tiktok.com/open_api/v1.3/event/track/', [
            'blocking' => false,
            'timeout' => 3,
            'headers' => ['Access-Token' => $tiktok_token, 'Content-Type' => 'application/json'],
            'body' => wp_json_encode([
                'event_source' => 'web',
                'event_source_id' => $s['tiktok_pixel'],
                'data' => [[
                    'event' => 'SubmitForm', 'event_time' => time(), 'event_id' => $event_id,
                    'user' => array_filter(['email' => $em, 'phone' => $ph, 'ip' => $ip, 'user_agent' => $ua]),
                    'page' => ['url' => $url],
                ]],
            ]),
        ]);
    }
}
