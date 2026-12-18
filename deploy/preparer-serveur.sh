#!/bin/sh
# Préparation du serveur des sites, une fois en root (et après une mise à jour de Youpi) :
# WP-CLI (version fixée, empreinte SHA-512 vérifiée) et tâches planifiées de WordPress
# (/usr/local/bin/youpi-wpcron, /etc/cron.d/youpi-wpcron), cœur WordPress commun
# (/usr/local/sbin/youpi-wp-coeur, /opt/youpi-wp).
# Youpi lui-même n'écrit rien hors des dossiers des sites de ses clients : il vérifie seulement
# que ces fichiers sont là. Fichier généré par « youpii script-serveur » (un test vérifie qu'il
# est à jour) : ne pas le modifier à la main.
set -eu
[ "$(id -u)" = 0 ] || { echo "À lancer en root." >&2; exit 1; }
test -x /usr/local/bin/wp || (t=$(mktemp) && curl -fsSL -o "$t" https://github.com/wp-cli/wp-cli/releases/download/v2.12.0/wp-cli-2.12.0.phar && echo 'be928f6b8ca1e8dfb9d2f4b75a13aa4aee0896f8a9a0a1c45cd5d2c98605e6172e6d014dda2e27f88c98befc16c040cbb2bd1bfa121510ea5cdf5f6a30fe8832  '"$t" | sha512sum -c --quiet - && install -m 755 -o root -g root "$t" /usr/local/bin/wp; r=$?; rm -f "$t"; exit $r)
id youpi-depot >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin youpi-depot
cat > /usr/local/bin/youpi-wpcron.tmp <<'YOUPI_FIN'
#!/bin/sh
# Youpi : tâches planifiées des sites WordPress (WP-Cron désactivé dans wp-config.php).
# PHP avec l'extension mysqli (le « php » par défaut du serveur peut ne pas l'avoir).
PHP=${YOUPI_PHP:-}
if [ -z "$PHP" ]; then
  for p in php $(ls -r /usr/bin/php[0-9]* 2>/dev/null); do
    "$p" -r 'exit(extension_loaded("mysqli") ? 0 : 1);' 2>/dev/null && PHP=$(command -v "$p") && break
  done
fi
[ -n "$PHP" ] || exit 1
for cfg in /var/www/clients/client*/web*/web/wp-config.php; do
  dir=${cfg%/wp-config.php}
  base=${dir%/web}
  # Liens symboliques refusés : le client contrôle le contenu de son dossier web.
  [ -L "$base" ] || [ -L "$dir" ] || [ -L "$cfg" ] && continue
  [ -f "$cfg" ] || continue
  grep -q DISABLE_WP_CRON "$cfg" || continue
  owner=$(stat -c %U "$dir")
  case "$owner" in web[0-9]*) ;; *) continue ;; esac
  timeout 300 nice -n 10 sudo -u "$owner" -- env HOME="$base/tmp" WP_CLI_CACHE_DIR="$base/tmp/.wp-cli/cache" \
    "$PHP" /usr/local/bin/wp --path="$dir" cron event run --due-now --quiet >/dev/null 2>&1
done
# Sites du cœur WordPress commun : configuration dans private/, cœur dans /opt/youpi-wp.
for cfg in /var/www/clients/client*/web*/private/wp-config.php; do
  base=${cfg%/private/wp-config.php}
  [ -L "$base" ] || [ -L "$base/private" ] || [ -L "$cfg" ] || [ -L "$base/web" ] && continue
  [ -f "$cfg" ] && [ -f "$base/web/index.php" ] || continue
  grep -q DISABLE_WP_CRON "$cfg" || continue
  owner=$(stat -c %U "$cfg")
  case "$owner" in web[0-9]*) ;; *) continue ;; esac
  [ "$owner" = "$(stat -c %U "$base/web")" ] || continue
  if grep -q "/current-pilote/" "$base/web/index.php"; then l=current-pilote; else l=current; fi
  timeout 300 nice -n 10 sudo -u "$owner" -- env -C "$base" HOME="$base/tmp" WP_CLI_CACHE_DIR="$base/tmp/.wp-cli/cache" \
    YOUPI_SITE_CONFIG="$cfg" "$PHP" /usr/local/bin/wp --path="/opt/youpi-wp/$l" cron event run --due-now --quiet >/dev/null 2>&1
done
YOUPI_FIN
chmod 755 /usr/local/bin/youpi-wpcron.tmp && mv /usr/local/bin/youpi-wpcron.tmp /usr/local/bin/youpi-wpcron
cat > /etc/cron.d/youpi-wpcron <<'YOUPI_FIN'
# Youpi : tâches planifiées de WordPress
*/10 * * * * root flock -n /run/youpi-wpcron.lock /usr/local/bin/youpi-wpcron
YOUPI_FIN
chmod 644 /etc/cron.d/youpi-wpcron
cat > /usr/local/sbin/youpi-wp-coeur.tmp <<'YOUPI_FIN'
#!/bin/sh
# Youpi : cœur WordPress commun (root). Fichier généré par « youpii script-serveur ».
#   youpi-wp-coeur installer [VERSION]   télécharge une version (sha1 vérifié) sans l'activer
#   youpi-wp-coeur pilote VERSION        passe les sites pilotes sur VERSION
#   youpi-wp-coeur basculer VERSION      passe tous les autres sites sur VERSION
#   youpi-wp-coeur retour VERSION [pilote]  revient sur VERSION (bases : voir la sauvegarde)
#   youpi-wp-coeur lister                versions, liens et sites
#   youpi-wp-coeur preparer              chargeur et extension commune à jour (preparer-serveur.sh)
# Avant chaque bascule, les bases des sites concernés sont sauvegardées dans
# /var/backups/youpi-wp/ : une base mise à jour (wp core update-db) ne redescend pas toute seule.
set -eu
DIR=/opt/youpi-wp
[ "$(id -u)" = 0 ] || { echo "À lancer en root." >&2; exit 1; }
PHP=${YOUPI_PHP:-}
if [ -z "$PHP" ]; then
  for p in php $(ls -r /usr/bin/php[0-9]* 2>/dev/null); do
    "$p" -r 'exit(extension_loaded("mysqli") ? 0 : 1);' 2>/dev/null && PHP=$(command -v "$p") && break
  done
fi

valide() { case "$1" in ''|*[!0-9.]*) echo "Version invalide : $1" >&2; exit 1 ;; esac; }

ecrire() {  # chemin mode : contenu lu sur l'entrée standard, remplacé d'un coup
  t=$(mktemp "$1.XXXXXX"); cat > "$t"; chown root:root "$t"; chmod "$2" "$t"; mv -f "$t" "$1"
}

commun() {
  mkdir -p "$DIR/commun/mu-plugins"; chown root:root "$DIR" "$DIR/commun" "$DIR/commun/mu-plugins"
  chmod 755 "$DIR" "$DIR/commun" "$DIR/commun/mu-plugins"
  ecrire "$DIR/commun/mu-plugins/youpi-commun.php" 644 <<'YOUPI_PHP'
<?php
/**
 * Plugin Name: Youpi – cœur commun
 * Description: WordPress est mis à jour par Youpi pour tous les sites à la fois.
 */
defined('ABSPATH') || exit;
// Personne ne met à jour le cœur depuis l'admin d'un site (il est en lecture seule, à root).
add_filter('map_meta_cap', function ($caps, $cap) {
    return $cap === 'update_core' ? array('do_not_allow') : $caps;
}, 10, 2);
add_filter('auto_update_core', '__return_false');
add_filter('allow_major_auto_core_updates', '__return_false');
add_filter('allow_minor_auto_core_updates', '__return_false');
add_filter('pre_site_transient_update_core', function () {
    return (object) array('last_checked' => time(), 'updates' => array(), 'version_checked' => get_bloginfo('version'));
});
remove_action('admin_init', '_maybe_update_core');
remove_action('wp_version_check', 'wp_version_check');
add_action('init', function () {
    remove_action('wp_maybe_auto_update', 'wp_maybe_auto_update');
});
YOUPI_PHP
  touch "$DIR/.production"
  for v in "$DIR"/[0-9]*; do
    [ -d "$v" ] && [ ! -L "$v" ] && ecrire "$v/wp-config.php" 644 <<'YOUPI_PHP'
<?php
/* Youpi : chargeur du cœur WordPress commun (fichier de root, réécrit par youpi-wp-coeur).
 * Trouve la configuration du site :
 *  - en web : <dossier du site>/private/wp-config.php, d'après DOCUMENT_ROOT (fixé par Apache) ;
 *  - en ligne de commande (WP-CLI) : variable d'environnement YOUPI_SITE_CONFIG.
 * N'accepte qu'un fichier sous /var/www/clients/, nommé private/wp-config.php et appartenant
 * à l'utilisateur du processus (chaque site a son PHP-FPM sous son propre utilisateur). */
$youpi_cfg = '';
if (PHP_SAPI === 'cli') {
    $youpi_cfg = (string) getenv('YOUPI_SITE_CONFIG');
} elseif (!empty($_SERVER['DOCUMENT_ROOT'])) {
    $youpi_root = realpath($_SERVER['DOCUMENT_ROOT']);
    if ($youpi_root !== false) {
        $youpi_cfg = dirname($youpi_root) . '/private/wp-config.php';
    }
}
$youpi_real = $youpi_cfg === '' ? false : realpath($youpi_cfg);
$youpi_ok = $youpi_real !== false && is_file($youpi_real)
    && preg_match('#^/var/www/clients/client[0-9]+/web[0-9]+/private/wp-config\.php$#', $youpi_real)
    && function_exists('posix_geteuid') && fileowner($youpi_real) === posix_geteuid();
if (!$youpi_ok) {
    if (PHP_SAPI === 'cli') {
        fwrite(STDERR, "Youpi : configuration du site introuvable ou refusée (YOUPI_SITE_CONFIG).\n");
        exit(1);
    }
    http_response_code(503);
    header('Retry-After: 300');
    echo 'Ce site est momentanément indisponible.';
    exit;
}
if (!defined('ABSPATH')) {
    define('ABSPATH', __DIR__ . '/');
}
define('WPMU_PLUGIN_DIR', '/opt/youpi-wp/mu-plugins');
require $youpi_real;
unset($youpi_cfg, $youpi_root, $youpi_real, $youpi_ok);
require_once ABSPATH . 'wp-settings.php';
YOUPI_PHP
  done
  if [ -d /etc/apache2/conf-available ]; then
    ecrire /etc/apache2/conf-available/youpi-wp-commun.conf 644 <<'YOUPI_CONF'
# Youpi : cœur WordPress commun. Rien n'est servi depuis /opt/youpi-wp sauf dans les sites qui
# l'autorisent (bloc ISPConfig du site, avec son propre PHP-FPM).
<Directory /opt/youpi-wp>
    Options None
    AllowOverride None
    Require all denied
</Directory>
YOUPI_CONF
    a2enconf -q youpi-wp-commun >/dev/null && apache2ctl -t 2>/dev/null && systemctl reload apache2 || true
  fi
}

installer() {
  v=${1:-}
  if [ -z "$v" ]; then
    v=$(curl -fsSL https://api.wordpress.org/core/version-check/1.7/ | "$PHP" -r '$d=json_decode(stream_get_contents(STDIN),true); echo $d["offers"][0]["version"] ?? "";')
  fi
  valide "$v"
  if [ -d "$DIR/$v" ]; then echo "WordPress $v déjà installé."; commun; return 0; fi
  t=$(mktemp -d)
  curl -fsSL -o "$t/wp.tar.gz" "https://wordpress.org/wordpress-$v.tar.gz"
  sum=$(curl -fsSL "https://wordpress.org/wordpress-$v.tar.gz.sha1" | cut -c1-40)
  echo "$sum  $t/wp.tar.gz" | sha1sum -c --quiet - || { rm -rf "$t"; echo "Empreinte sha1 fausse : arrêt." >&2; exit 1; }
  mkdir "$t/x" && tar -xzf "$t/wp.tar.gz" -C "$t/x" --no-same-owner
  rm -rf "$t/x/wordpress/wp-content" "$t/x/wordpress/wp-config-sample.php"
  chown -R root:root "$t/x/wordpress"
  find "$t/x/wordpress" -type d -exec chmod 755 {} + && find "$t/x/wordpress" -type f -exec chmod 644 {} +
  mkdir -p "$DIR" && mv "$t/x/wordpress" "$DIR/$v" && rm -rf "$t"
  commun
  for l in current current-pilote; do [ -e "$DIR/$l" ] || lier "$v" "$l"; done
  echo "WordPress $v installé dans $DIR/$v."
}

lier() {  # version lien : remplacement atomique du lien
  ln -sfn "$1" "$DIR/.$2.tmp" && mv -T "$DIR/.$2.tmp" "$DIR/$2"
}

sites() {  # sites du cœur commun sur ce lien
  for cfg in /var/www/clients/client*/web*/private/wp-config.php; do
    base=${cfg%/private/wp-config.php}
    [ -L "$base" ] || [ -L "$base/private" ] || [ -L "$cfg" ] || [ -L "$base/web" ] && continue
    [ -f "$cfg" ] && [ -f "$base/web/index.php" ] || continue
    grep -q YOUPI_COEUR_COMMUN "$cfg" || continue
    if grep -q "/current-pilote/" "$base/web/index.php"; then l=current-pilote; else l=current; fi
    [ "$l" = "$1" ] && echo "$base"
  done
  return 0
}

wp_site() {  # dossier lien commande... : WP-CLI sous l'utilisateur du site
  base=$1; l=$2; shift 2
  owner=$(stat -c %U "$base/private/wp-config.php")
  case "$owner" in web[0-9]*) ;; *) return 1 ;; esac
  [ "$owner" = "$(stat -c %U "$base/web")" ] || return 1
  timeout 600 sudo -u "$owner" -- env -C "$base" HOME="$base/tmp" WP_CLI_CACHE_DIR="$base/tmp/.wp-cli/cache" \
    YOUPI_SITE_CONFIG="$base/private/wp-config.php" "$PHP" /usr/local/bin/wp --path="$DIR/$l" "$@"
}

recharger_php() {
  systemctl list-units --type=service --state=running --no-legend 'php*-fpm.service' | awk '{print $1}' |
    while read -r s; do systemctl reload "$s"; done
}

basculer() {  # version lien
  v=$1; l=$2; valide "$v"
  [ -d "$DIR/$v" ] || installer "$v"
  avant=$(readlink "$DIR/$l" || echo "")
  liste=$(sites "$l")
  sauve=/var/backups/youpi-wp/$(date +%Y%m%d-%H%M%S)-$l-$avant-vers-$v
  mkdir -p "$sauve" && chmod 700 /var/backups/youpi-wp "$sauve"
  for base in $liste; do
    db=$(wp_site "$base" "$l" config get DB_NAME --config-file="$base/private/wp-config.php" 2>/dev/null || echo "")
    case "$db" in ''|*[!A-Za-z0-9_]*) echo "Base introuvable pour $base : arrêt avant bascule." >&2; exit 1 ;; esac
    mysqldump --single-transaction --quick "$db" | gzip > "$sauve/$db.sql.gz"
  done
  echo "Bases sauvegardées dans $sauve."
  lier "$v" "$l"
  recharger_php
  echec=0
  for base in $liste; do
    if wp_site "$base" "$l" core update-db --quiet; then
      url=$(wp_site "$base" "$l" option get home 2>/dev/null || echo "")
      code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 30 "$url/?youpi-verif=$(date +%s)" || echo 000)
      case "$code" in 2*|3*) echo "OK   $url ($code)" ;; *) echo "ÉCHEC $url ($code)"; echec=1 ;; esac
    else
      echo "ÉCHEC mise à jour de la base : $base"; echec=1
    fi
  done
  echo "$l → WordPress $v."
  if [ "$echec" = 1 ]; then
    echo "Des sites ont un problème. Retour possible : youpi-wp-coeur retour $avant$( [ "$l" = current-pilote ] && echo ' pilote')" >&2
    echo "(bases d'avant la bascule : $sauve)" >&2
    exit 2
  fi
}

case "${1:-}" in
  installer) installer "${2:-}" ;;
  pilote) basculer "${2:?version}" current-pilote ;;
  basculer) basculer "${2:?version}" current ;;
  retour)
    valide "${2:?version}"; [ -d "$DIR/$2" ] || { echo "Version absente : $2" >&2; exit 1; }
    if [ "${3:-}" = pilote ]; then lier "$2" current-pilote; else lier "$2" current; fi
    recharger_php; echo "Retour sur WordPress $2." ;;
  lister)
    for l in current current-pilote; do echo "$l → $(readlink "$DIR/$l" 2>/dev/null || echo '(aucun)') : $(sites "$l" | wc -l) site(s)"; done
    ls -d "$DIR"/[0-9]* 2>/dev/null || true ;;
  preparer)
    if [ -e "$DIR/current" ]; then commun; else installer "${2:-}"; fi
    # File pilote créée sur la même version que tous les sites (rien ne change pour eux).
    [ -e "$DIR/current-pilote" ] || lier "$(readlink "$DIR/current")" current-pilote ;;
  *) sed -n '2,10p' "$0"; exit 1 ;;
esac
YOUPI_FIN
chmod 700 /usr/local/sbin/youpi-wp-coeur.tmp && mv /usr/local/sbin/youpi-wp-coeur.tmp /usr/local/sbin/youpi-wp-coeur
/usr/local/sbin/youpi-wp-coeur preparer
echo 'Serveur prêt pour les sites Youpi (WP-CLI, tâches planifiées, cœur WordPress commun).'
