#!/bin/sh
# Sauvegarde chiffrée hors du serveur, avec restic, vers un stockage objet compatible S3
# (Contabo Object Storage, Backblaze B2, AWS S3...). Tout est chiffré sur le VPS avant envoi.
#
#   sh deploy/sauvegarde.sh installer     # une fois : restic, réglages, tâche de 3 h du matin
#   sh deploy/sauvegarde.sh               # une sauvegarde maintenant
#   sh deploy/sauvegarde.sh liste         # sauvegardes disponibles
#   sh deploy/sauvegarde.sh test          # restauration d'essai dans /tmp (à faire une fois par mois)
#
# Sauvegardé : toutes les bases MySQL/MariaDB, /var/www (sites), /var/vmail (e-mails),
# /etc (configuration du serveur et /etc/youpii.env), /usr/local/ispconfig, /opt/youpii
# (comptes, versions et mots de passe des sites Youpii).
# Réglages dans /etc/youpii-sauvegarde.env (lisible par root seulement).
set -eu

REGLAGES=/etc/youpii-sauvegarde.env
TRAVAIL=/var/backups/youpii
CHEMINS="/var/www /var/vmail /etc /usr/local/ispconfig /opt/youpii $TRAVAIL"

installer() {
    apt-get update -qq && apt-get install -y -qq restic
    if [ ! -f "$REGLAGES" ]; then
        umask 077
        cat > "$REGLAGES" <<'EOF'
# Stockage objet (exemple Contabo : s3:https://eu2.contabostorage.com/youpii-sauvegardes)
# Valeurs avec espaces ou caractères spéciaux ($, `, ") : entre guillemets simples.
RESTIC_REPOSITORY=
# Mot de passe de chiffrement : à garder AUSSI hors du serveur (gestionnaire de mots de passe).
# Sans lui, les sauvegardes sont illisibles, même pour vous.
RESTIC_PASSWORD=
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
# Facultatif : adresse appelée après chaque sauvegarde réussie (healthchecks.io, Better Stack...),
# qui vous prévient quand une nuit manque.
SAUVEGARDE_PING_URL=
# Durées de conservation
GARDER_JOURS=14
GARDER_SEMAINES=8
GARDER_MOIS=6
EOF
        echo "Remplissez $REGLAGES (nano $REGLAGES), puis relancez : sh $0 installer"
        exit 0
    fi
    charger
    restic cat config >/dev/null 2>&1 || restic init
    script=$(readlink -f "$0")
    cat > /etc/cron.d/youpii-sauvegarde <<EOF
# Sauvegarde Youpii chaque nuit à 3 h (heure du serveur)
0 3 * * * root sh $script >> /var/log/youpii-sauvegarde.log 2>&1
EOF
    echo "Installé. Première sauvegarde : sh $script"
}

charger() {
    [ -f "$REGLAGES" ] || { echo "Réglages absents : sh $0 installer"; exit 1; }
    set -a
    . "$REGLAGES"
    set +a
    [ -n "${RESTIC_REPOSITORY:-}" ] && [ -n "${RESTIC_PASSWORD:-}" ] || { echo "Complétez $REGLAGES"; exit 1; }
}

sauvegarder() {
    charger
    echo "=== $(date '+%Y-%m-%d %H:%M') sauvegarde"
    mkdir -p "$TRAVAIL" && chmod 700 "$TRAVAIL"
    # Bases : copie cohérente sans bloquer les sites (InnoDB).
    # (sans tube : une erreur de mysqldump arrête la sauvegarde au lieu de passer inaperçue)
    mysqldump --all-databases --single-transaction --quick --routines --events --triggers \
        > "$TRAVAIL/bases.sql.tmp"
    gzip -f "$TRAVAIL/bases.sql.tmp"
    mv "$TRAVAIL/bases.sql.tmp.gz" "$TRAVAIL/bases.sql.gz"
    existants=""
    for chemin in $CHEMINS; do
        [ -e "$chemin" ] && existants="$existants $chemin"
    done
    # shellcheck disable=SC2086
    restic backup $existants --one-file-system --tag youpii \
        --exclude '/var/www/*/tmp' --exclude '/var/www/clients/*/*/tmp' \
        --exclude '/var/www/*/log' --exclude '/var/www/clients/*/*/log' \
        --exclude '*/wp-content/cache'
    restic forget --tag youpii --prune \
        --keep-daily "${GARDER_JOURS:-14}" --keep-weekly "${GARDER_SEMAINES:-8}" --keep-monthly "${GARDER_MOIS:-6}"
    # Le dimanche : on relit une partie des données envoyées pour vérifier qu'elles sont saines.
    if [ "$(date +%u)" = 7 ]; then
        restic check --read-data-subset=5%
    fi
    if [ -n "${SAUVEGARDE_PING_URL:-}" ]; then
        curl -fsS -m 10 --retry 3 "$SAUVEGARDE_PING_URL" >/dev/null || true
    fi
    echo "=== sauvegarde terminée"
}

tester() {
    charger
    cible=$(mktemp -d /tmp/youpii-restauration-XXXX)
    restic restore latest --tag youpii --target "$cible" --include /opt/youpii --include "$TRAVAIL"
    echo "Restauré dans $cible :"
    ls -la "$cible/opt/youpii" 2>/dev/null || true
    gzip -t "$cible$TRAVAIL/bases.sql.gz" && echo "Copie des bases lisible."
    echo "Vérifiez puis effacez : rm -rf $cible"
}

case "${1:-sauvegarder}" in
    installer) installer ;;
    liste) charger; restic snapshots --tag youpii ;;
    test) tester ;;
    sauvegarder) sauvegarder ;;
    *) echo "Usage : sh $0 [installer|liste|test]"; exit 1 ;;
esac
