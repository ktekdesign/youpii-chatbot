<?php
define('ABSPATH', '/');
define('HOUR_IN_SECONDS', 3600);
$GLOBALS['hooks']=[]; $GLOBALS['mails']=[]; $GLOBALS['posts']=[]; $GLOBALS['transients']=[];
function add_action($h,$cb){ $GLOBALS['hooks'][$h][]=$cb; } function add_filter($h,$cb,...$a){ $GLOBALS["filters"][$h][]=$cb; }
function register_setting(...$a){} function register_post_type(...$a){} function __($s){return $s;} function get_theme_file_uri($f){return $f;}
function register_rest_route($ns,$r,$args){ $GLOBALS['route']=$args; }
function home_url($p='/'){ return 'https://site.test'.$p; }
function wp_parse_url($u,$c){ return parse_url($u,$c); }
function sanitize_text_field($s){ return trim(preg_replace('/[\r\n\t]+/',' ',strip_tags($s))); }
function sanitize_textarea_field($s){ return trim(strip_tags($s)); }
function sanitize_email($s){ return filter_var(trim($s), FILTER_VALIDATE_EMAIL) ?: ''; }
function get_transient($k){ return $GLOBALS['transients'][$k] ?? false; }
function set_transient($k,$v,$t){ $GLOBALS['transients'][$k]=$v; }
function wp_specialchars_decode($s){return $s;} function get_bloginfo($k){return 'Studio Lagune';}
function wp_insert_post($p){ $GLOBALS['posts'][]=$p; return 1; }
function get_option($k,$d=''){ return $k==='admin_email' ? 'admin@site.test' : $d; }
function wp_mail($to,$s,$b,$h){ $GLOBALS['mails'][]=[$to,$s,$h]; return true; }
class WP_REST_Response { public $status; public $headers=[]; function __construct($d,$s){$this->status=$s;} function header($k,$v){$this->headers[$k]=$v;} }
class WP_REST_Request { function __construct(public array $p){} function get_param($k){ return $this->p[$k] ?? null; } }
require __DIR__ . '/../../youpii/wordpress_theme/youpii/functions.php';
foreach ($GLOBALS['hooks']['rest_api_init'] as $cb) $cb();
$cb = $GLOBALS['route']['callback'];
function show($r){ echo $r->status.' '.$r->headers['Location']."\n"; }
show($cb(new WP_REST_Request(['nom'=>'Awa','telephone'=>'+229 01 97','message'=>'Bonjour','retour'=>'/contact/','site_web'=>''])));
show($cb(new WP_REST_Request(['nom'=>'','message'=>'x','telephone'=>'1','retour'=>'https://evil.test/x/'])));
show($cb(new WP_REST_Request(['nom'=>'Bot','message'=>'spam','telephone'=>'1','site_web'=>'http://spam','retour'=>'/contact/'])));
show($cb(new WP_REST_Request(['nom'=>'Kofi','email'=>'k@x.bj','message'=>"Salut\nDevis",'retour'=>'/contact/'])));
echo count($GLOBALS['mails'])." mails\n";
for($i=0;$i<5;$i++) $last=$cb(new WP_REST_Request(['nom'=>'A','telephone'=>'1','message'=>'m','retour'=>'/contact/']));
show($last);
// IP du visiteur derrière Cloudflare
$_SERVER['REMOTE_ADDR'] = '172.70.1.2'; $_SERVER['HTTP_CF_CONNECTING_IP'] = '41.85.160.10';
echo youpii_theme_client_ip()."\n";
$_SERVER['REMOTE_ADDR'] = '2a06:98c1::5';
echo youpii_theme_client_ip()."\n";
$_SERVER['REMOTE_ADDR'] = '5.6.7.8';  // pas Cloudflare : en-tête ignoré
echo youpii_theme_client_ip()."\n";
