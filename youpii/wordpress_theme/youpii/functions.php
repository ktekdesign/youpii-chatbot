<?php
/**
 * Thème Youpii : fonctions du thème (styles, polices, formulaire de contact, bouton WhatsApp).
 * Les pages, l'en-tête et le pied de page sont écrits par Youpii au moment de la publication.
 */

if (!defined('ABSPATH')) {
    exit;
}

define('YOUPII_THEME_VERSION', '0.4.3');

// L'ancienne extension « Youpii Passerelle » fait double emploi avec ce thème :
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

// Réglages écrits par Youpii au moment de la publication (API REST /wp/v2/settings).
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
    // Paramètres du lien Google Fonts choisis par Youpii (ex. family=Lora:wght@400;700&family=Inter:wght@400;600).
    register_setting('general', 'youpii_fonts', [
        'type' => 'string',
        'default' => '',
        'show_in_rest' => true,
        'sanitize_callback' => function ($value) {
            $value = (string) $value;
            return preg_match('/^[A-Za-z0-9+:;@&=,.]{0,300}$/', $value) ? $value : '';
        },
    ]);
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

// Feuille de style Youpii et polices, sur le site et dans l'éditeur.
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
                 'sujet' => '[%s] Nouveau message de %s', 'nom' => 'Nom', 'tel' => 'Téléphone', 'email' => 'E-mail'],
        'en' => ['messages' => 'Messages received', 'message' => 'Message received', 'whatsapp' => 'Chat on WhatsApp',
                 'sujet' => '[%s] New message from %s', 'nom' => 'Name', 'tel' => 'Phone', 'email' => 'Email'],
        'pt' => ['messages' => 'Mensagens recebidas', 'message' => 'Mensagem recebida', 'whatsapp' => 'Escrever no WhatsApp',
                 'sujet' => '[%s] Nova mensagem de %s', 'nom' => 'Nome', 'tel' => 'Telefone', 'email' => 'E-mail'],
        'pt_BR' => ['messages' => 'Mensagens recebidas', 'message' => 'Mensagem recebida', 'whatsapp' => 'Fale no WhatsApp',
                 'sujet' => '[%s] Nova mensagem de %s', 'nom' => 'Nome', 'tel' => 'Telefone', 'email' => 'E-mail'],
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
    $key = 'youpii_rl_' . md5($_SERVER['REMOTE_ADDR'] ?? '');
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

    return youpii_theme_redirect($back . '#yp-envoye');
}
