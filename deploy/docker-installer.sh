#!/usr/bin/env bash
# Installe ou met à jour Youpi avec Docker sur le VPS. À lancer en root depuis le dépôt cloné :
#   git clone https://github.com/ktekdesign/youpii-chatbot.git /opt/youpii/src
#   bash /opt/youpii/src/deploy/docker-installer.sh
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DATA=/opt/youpii/donnees
UID_YOUPII=10001  # utilisateur du conteneur (voir Dockerfile)

command -v docker >/dev/null || { echo "Installez d'abord Docker : https://docs.docker.com/engine/install/"; exit 1; }
docker compose version >/dev/null || { echo "Il manque le plugin docker compose."; exit 1; }

# 1. Dossier des données (sites générés, photos, mots de passe clients, clé SSH)
mkdir -p "$DATA/versions" "$DATA/ssh" "$DATA/redis"

# 2. Clé SSH réservée à Youpi, acceptée par root seulement depuis ce serveur
KEY="$DATA/ssh/id_ed25519"
if [ ! -f "$KEY" ]; then
  ssh-keygen -q -t ed25519 -N "" -C "youpii-docker@$(hostname)" -f "$KEY"
  mkdir -p /root/.ssh && chmod 700 /root/.ssh
  echo "from=\"127.0.0.1\" $(cat "$KEY.pub")" >> /root/.ssh/authorized_keys
  chmod 600 /root/.ssh/authorized_keys
fi
# Clé SSH de ce serveur, pour que Youpi refuse toute autre clé (YOUPII_SSH_KNOWN_HOSTS)
if [ ! -s "$DATA/ssh/known_hosts" ]; then
  ssh-keyscan -q -t ed25519 127.0.0.1 > "$DATA/ssh/known_hosts"
  attendu=$(awk '{print $2}' /etc/ssh/ssh_host_ed25519_key.pub)
  grep -q "$attendu" "$DATA/ssh/known_hosts" || { echo "Clé SSH inattendue sur 127.0.0.1 : arrêt."; rm -f "$DATA/ssh/known_hosts"; exit 1; }
fi
chown -R "$UID_YOUPII" "$DATA"
chmod 700 "$DATA" "$DATA/ssh" "$DATA/redis"

# 3. Réglages (à remplir une fois)
if [ ! -f /etc/youpii.env ]; then
  install -m 600 "$SRC/deploy/youpii.env.exemple" /etc/youpii.env
  echo ">> Remplissez /etc/youpii.env puis relancez ce script."
  exit 0
fi

# 4. Construction et démarrage. Limites CPU/RAM : docker compose ne lit pas /etc/youpii.env
# pour ses propres réglages, on recopie seulement ces lignes dans .env (sans secret).
cd "$SRC"
grep -E '^YOUPII_(CPUS|RAM|REDIS_MEMOIRE|REDIS_RAM)=' /etc/youpii.env > .env || true
chmod 600 .env
if [ ! -d /run/youpii/secrets ]; then
  echo "!! /run/youpii/secrets n'existe pas : lancer systemctl start youpi-secrets" >&2
  exit 1
fi
docker compose up -d --build
sleep 5
docker compose ps
PORT=$(sed -n 's/^YOUPII_WEB_PORT=\([0-9]*\).*/\1/p' /etc/youpii.env | tail -1)
PORT=${PORT:-8000}
curl -fsS "http://127.0.0.1:$PORT/api/config" && echo && echo ">> Youpi répond sur 127.0.0.1:$PORT"
