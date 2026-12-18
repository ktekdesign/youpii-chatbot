"""Cœur WordPress commun à tous les sites (validé par Christian après un essai sur srv1).

Un seul exemplaire de WordPress, en lecture seule et à root, dans /opt/youpi-wp/<version> ;
deux liens : « current » (tous les sites) et « current-pilote » (sites pilotes, pour essayer une
nouvelle version par vagues). Chaque site garde chez lui :
  - sa configuration : <site>/private/wp-config.php (600, utilisateur du site) ;
  - son wp-content (thème, extensions, médias, langues) ;
  - de petits fichiers PHP d'entrée dans son dossier web (index.php, wp-login.php...), sans lien
    symbolique ;
  - son .htaccess, écrit par Youpi.
/wp-admin et /wp-includes sont servis depuis le cœur par des directives Apache du site
(ISPConfig), avec le PHP-FPM du site : le code tourne toujours sous l'utilisateur du site.
La mise à jour de WordPress se fait sur le serveur (youpi-wp-coeur), jamais par Youpi ni par
le client.
"""

from __future__ import annotations

import re
import secrets
import shlex

from . import config

MARQUE = "YOUPI_COEUR_COMMUN"
DEBUT = "# Youpi : cœur WordPress commun (début, géré par Youpi)"
FIN = "# Youpi : cœur WordPress commun (fin)"
LIENS = ("current", "current-pilote")
SAFE_PATH = re.compile(r"^/[A-Za-z0-9._/-]+$")
SITE_BASE = re.compile(r"^/var/www/clients/client\d+/web\d+$")

# Fichiers d'entrée de WordPress à la racine du site (xmlrpc.php reste bloqué par le serveur,
# mais le fichier existe pour que les extensions qui le testent ne voient pas d'erreur PHP).
ENTREES = ("index.php", "wp-login.php", "wp-cron.php", "xmlrpc.php", "wp-comments-post.php",
           "wp-activate.php", "wp-signup.php", "wp-trackback.php", "wp-mail.php", "wp-links-opml.php")


def coeur_dir() -> str:
    d = config.WP_COMMUN_DIR.rstrip("/")
    if not SAFE_PATH.match(d):
        raise ValueError(f"YOUPII_WP_COMMUN_DIR invalide : {d!r}")
    return d


def lien(domain: str) -> str:
    """Lien du cœur utilisé par ce site : « current-pilote » pour les sites pilotes."""
    return "current-pilote" if domain.lower() in config.WP_COMMUN_PILOTES else "current"


def coeur(domain: str) -> str:
    return f"{coeur_dir()}/{lien(domain)}"


def base_of(web: dict) -> str:
    base = web["document_root"].rstrip("/")
    if not SITE_BASE.match(base):
        raise ValueError(f"Dossier de site inattendu : {base!r}")
    return base


def config_path(web: dict) -> str:
    return base_of(web) + "/private/wp-config.php"


def socket(web: dict) -> str:
    path = config.WP_COMMUN_SOCKET.format(id=int(web["domain_id"]))
    if not SAFE_PATH.match(path):
        raise ValueError(f"YOUPII_WP_COMMUN_SOCKET invalide : {path!r}")
    return path


def apache_directives(web: dict) -> str:
    """Bloc Apache du site : /wp-admin et /wp-includes servis depuis le cœur, PHP exécuté par
    le PHP-FPM du site (ISPConfig n'a pas de variable pour le socket : chemin écrit en clair)."""
    c = coeur(web.get("domain", ""))
    return "\n".join((
        DEBUT,
        f"Alias /wp-admin {c}/wp-admin",
        f"Alias /wp-includes {c}/wp-includes",
        f"<Directory {coeur_dir()}>",
        "    Options -Indexes +FollowSymLinks",
        "    AllowOverride None",
        "    Require all granted",
        '    <FilesMatch "\\.php$">',
        '        <If "-f %{REQUEST_FILENAME}">',
        f'            SetHandler "proxy:unix:{socket(web)}|fcgi://localhost"',
        "        </If>",
        "    </FilesMatch>",
        "</Directory>",
        FIN,
    ))


def merge_directives(current: str, block: str) -> str:
    """Remplace le bloc Youpi dans les directives du site, sans toucher au reste."""
    pattern = re.compile(re.escape(DEBUT) + r".*?" + re.escape(FIN) + r"\n?", re.S)
    rest = pattern.sub("", current or "").strip()
    return (rest + "\n" + block if rest else block) + "\n"


def merge_open_basedir(current: str) -> str:
    """Ajoute le cœur aux dossiers permis à PHP (open_basedir) du site."""
    parts = [p for p in (current or "").split(":") if p]
    if coeur_dir() not in parts:
        parts.append(coeur_dir())
    return ":".join(parts)


def _php(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def site_config(web: dict, db_name: str, db_user: str, db_password: str, extra_php: str = "") -> str:
    """wp-config.php du site (dans private/, hors du dossier web). Pas de require de
    wp-settings.php : le chargeur du cœur s'en charge (et WP-CLI le retire de son côté)."""
    base = base_of(web)
    lines = [
        "<?php",
        f"// {MARQUE} : configuration de ce site. Le cœur WordPress commun ({coeur_dir()})",
        "// lit ce fichier ; il ne doit pas charger wp-settings.php lui-même.",
        f"define('DB_NAME', {_php(db_name)});",
        f"define('DB_USER', {_php(db_user)});",
        f"define('DB_PASSWORD', {_php(db_password)});",
        "define('DB_HOST', 'localhost');",
        "define('DB_CHARSET', 'utf8mb4');",
        "define('DB_COLLATE', '');",
    ]
    for key in ("AUTH_KEY", "SECURE_AUTH_KEY", "LOGGED_IN_KEY", "NONCE_KEY",
                "AUTH_SALT", "SECURE_AUTH_SALT", "LOGGED_IN_SALT", "NONCE_SALT"):
        lines.append(f"define('{key}', {_php(secrets.token_urlsafe(48))});")
    lines += [
        "$table_prefix = 'wp_';",
        f"define('WP_CONTENT_DIR', {_php(base + '/web/wp-content')});",
        f"define('WP_TEMP_DIR', {_php(base + '/tmp')});",
        "define('FS_METHOD', 'direct');",
        "define('WP_AUTO_UPDATE_CORE', false);",
        "define('DISALLOW_FILE_EDIT', true);",
        # Pas de DISALLOW_FILE_MODS : le client garde ses extensions et ses thèmes.
    ]
    if extra_php:
        lines.append(extra_php)
    return "\n".join(lines) + "\n"


def entree(name: str, domain: str) -> str:
    """Petit fichier d'entrée du dossier web : il charge le fichier du même nom dans le cœur."""
    target = f"{coeur(domain)}/" + ("wp-blog-header.php" if name == "index.php" else name)
    head = "define('WP_USE_THEMES', true);\n" if name == "index.php" else ""
    return f"<?php\n// {MARQUE} : fichier d'entrée (géré par Youpi).\n{head}require {_php(target)};\n"


def wp_cli(web: dict, php: str) -> str:
    """WP-CLI sous l'utilisateur du site, sur le cœur commun, avec la configuration du site.
    env -C : WP-CLI tourne depuis le dossier du site (ses sous-processus échouent sinon)."""
    q = shlex.quote
    base = base_of(web)
    home = base + "/tmp"
    return (f"sudo -u {q(web['system_user'])} -- env -C {q(base)} HOME={q(home)} "
            f"WP_CLI_CACHE_DIR={q(home + '/.wp-cli/cache')} YOUPI_SITE_CONFIG={q(config_path(web))} "
            f"{q(php)} /usr/local/bin/wp --path={q(coeur(web.get('domain', '')))}")


# --- Fichiers du serveur (installés en root par deploy/preparer-serveur.sh) ------------------

CHARGEUR_PHP = r"""<?php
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
define('WPMU_PLUGIN_DIR', '__DIR__COMMUN/mu-plugins');
require $youpi_real;
unset($youpi_cfg, $youpi_root, $youpi_real, $youpi_ok);
require_once ABSPATH . 'wp-settings.php';
"""

MU_PLUGIN_PHP = r"""<?php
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
"""

APACHE_CONF = """# Youpi : cœur WordPress commun. Rien n'est servi depuis {dir} sauf dans les sites qui
# l'autorisent (bloc ISPConfig du site, avec son propre PHP-FPM).
<Directory {dir}>
    Options None
    AllowOverride None
    Require all denied
</Directory>
"""

COEUR_SCRIPT = r"""#!/bin/sh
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
DIR=__DIR__COMMUN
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
__MU_PLUGIN__YOUPI_PHP
  touch "$DIR/.production"
  for v in "$DIR"/[0-9]*; do
    [ -d "$v" ] && [ ! -L "$v" ] && ecrire "$v/wp-config.php" 644 <<'YOUPI_PHP'
__CHARGEUR__YOUPI_PHP
  done
  if [ -d /etc/apache2/conf-available ]; then
    ecrire /etc/apache2/conf-available/youpi-wp-commun.conf 644 <<'YOUPI_CONF'
__APACHE__YOUPI_CONF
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
"""


def coeur_script() -> str:
    d = coeur_dir()
    return (COEUR_SCRIPT.replace("__DIR__COMMUN", d)
            .replace("__MU_PLUGIN__", MU_PLUGIN_PHP)
            .replace("__CHARGEUR__", CHARGEUR_PHP.replace("__DIR__COMMUN", d))
            .replace("__APACHE__", APACHE_CONF.format(dir=d)))
