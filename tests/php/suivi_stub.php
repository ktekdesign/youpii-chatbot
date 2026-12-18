<?php
define('ABSPATH', '/');
define('HOUR_IN_SECONDS', 3600);
$GLOBALS['hooks']=[]; $GLOBALS['settings']=[]; $GLOBALS['opts']=[]; $GLOBALS['remote']=[]; $GLOBALS['scripts']=[];
function add_action($h,$cb){ $GLOBALS['hooks'][$h][]=$cb; } function add_filter($h,$cb,...$a){}
function register_setting($g,$n,$a=[]){ $GLOBALS['settings'][$n]=$a; } function register_post_type(...$a){} function add_post_type_support(...$a){}
function get_theme_file_uri($f){return $f;} function register_rest_route($ns,$r,$args){ $GLOBALS['route']=$args; }
function home_url($p='/'){ return 'https://site.test'.$p; } function wp_parse_url($u,$c){ return parse_url($u,$c); }
function sanitize_text_field($s){ return trim(strip_tags($s)); } function sanitize_textarea_field($s){ return trim(strip_tags($s)); }
function sanitize_email($s){ return filter_var(trim($s), FILTER_VALIDATE_EMAIL) ?: ''; }
function get_transient($k){ return false; } function set_transient($k,$v,$t){}
function wp_specialchars_decode($s){return $s;} function get_bloginfo($k){return 'Studio';}
function wp_insert_post($p){ return 1; } function wp_mail(...$a){ return true; }
function get_option($k,$d=''){ return $GLOBALS['opts'][$k] ?? ($k==='admin_email' ? 'a@site.test' : $d); }
function wp_json_encode($v,$f=0){ return json_encode($v,$f); }
function wp_generate_password($n,$a,$b){ return str_repeat('a',$n); }
function wp_remote_post($url,$args){ $GLOBALS['remote'][]=[$url,$args]; }
function is_user_logged_in(){ return false; } function youpii_test_noop(){}
function wp_enqueue_script($h,...$a){ $GLOBALS['scripts'][]=$h; } function wp_add_inline_script($h,$js,$pos){ $GLOBALS['inline']=$js; }
function get_locale(){ return 'fr_FR'; }
class WP_REST_Response { public $status; public $headers=[]; function __construct($d,$s){$this->status=$s;} function header($k,$v){$this->headers[$k]=$v;} }
class WP_REST_Request { function __construct(public array $p){} function get_param($k){ return $this->p[$k] ?? null; } }
require __DIR__ . '/../../youpii/wordpress_theme/youpii/functions.php';
foreach ($GLOBALS['hooks']['init'] as $cb) $cb();
foreach ($GLOBALS['hooks']['rest_api_init'] as $cb) $cb();
$san = $GLOBALS['settings']['youpii_suivi']['sanitize_callback'];
// 1. Nettoyage : identifiants valides gardés, le reste vidé (dont une injection).
$v = $san(json_encode(['meta_pixel'=>'1234 5678 9012 345','google_analytics'=>'g-ab12cd34ef','tiktok_pixel'=>'</script><script>x','bandeau'=>false]));
echo $v."\n";
// Formulaire de l'admin : case du bandeau décochée = pas de clé.
echo $san(['google_ads'=>'AW-123456789'])."\n";
// 2. Sans pixel : pas de cookie, pas d'envoi serveur.
$cb = $GLOBALS['route']['callback'];
$r = $cb(new WP_REST_Request(['nom'=>'Awa','email'=>'Awa@X.bj','telephone'=>'+229 01 97','message'=>'Bonjour','retour'=>'/contact/']));
echo (isset($r->headers['Set-Cookie']) ? 'cookie' : 'pas de cookie').' '.count($GLOBALS['remote'])."\n";
// 3. Pixels + jetons, bandeau actif, visiteur sans accord : cookie mais pas d'envoi serveur.
$GLOBALS['opts']['youpii_suivi'] = json_encode(['meta_pixel'=>'123456789012345','tiktok_pixel'=>'C9ABCDEF0123456789AB']);
$GLOBALS['opts']['youpii_meta_capi_token'] = 'EAAtoken'; $GLOBALS['opts']['youpii_tiktok_events_token'] = 'tt_token';
$r = $cb(new WP_REST_Request(['nom'=>'Awa','email'=>'Awa@X.bj','telephone'=>'+229 01 97','message'=>'Bonjour','retour'=>'/contact/']));
echo $r->headers['Set-Cookie'].' '.count($GLOBALS['remote'])."\n";
// 4. Avec l'accord (yp_ok=1) : API Conversions Meta et Events API TikTok, même identifiant d'événement.
$r = $cb(new WP_REST_Request(['nom'=>'Awa','email'=>'Awa@X.bj','telephone'=>'+229 01 97','message'=>'Bonjour','retour'=>'/contact/','yp_ok'=>'1']));
foreach ($GLOBALS['remote'] as [$url, $args]) {
    $body = is_array($args['body']) ? $args['body']['data'] : $args['body'];
    echo $url.' '.(str_contains($body, 'ypaaaaaaaaaaaaaa') ? 'id' : 'sans-id').' '.(str_contains($body, hash('sha256','awa@x.bj')) ? 'email-hache' : 'email?').' '.(str_contains($body, 'Awa@X.bj') ? 'EMAIL-EN-CLAIR' : 'ok')."\n";
}
// 5. Script et réglages injectés dans la page, sans les jetons.
foreach ($GLOBALS['hooks']['wp_enqueue_scripts'] as $cb2) $cb2();
echo implode(',', $GLOBALS['scripts'])."\n";
echo (str_contains($GLOBALS['inline'], 'EAAtoken') || str_contains($GLOBALS['inline'], 'tt_token') ? 'JETON-FUITE' : 'sans jeton')."\n";
