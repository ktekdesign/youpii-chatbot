#!/bin/sh
# Préparation du serveur des sites, une fois en root (et après une mise à jour de Youpi) :
# WP-CLI (version fixée, empreinte SHA-512 vérifiée) et tâches planifiées de WordPress
# (/usr/local/bin/youpi-wpcron, /etc/cron.d/youpi-wpcron).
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
YOUPI_FIN
chmod 755 /usr/local/bin/youpi-wpcron.tmp && mv /usr/local/bin/youpi-wpcron.tmp /usr/local/bin/youpi-wpcron
cat > /etc/cron.d/youpi-wpcron <<'YOUPI_FIN'
# Youpi : tâches planifiées de WordPress
*/10 * * * * root flock -n /run/youpi-wpcron.lock /usr/local/bin/youpi-wpcron
YOUPI_FIN
chmod 644 /etc/cron.d/youpi-wpcron
echo 'Serveur prêt pour les sites Youpi (WP-CLI, tâches planifiées).'
