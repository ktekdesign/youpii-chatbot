#!/usr/bin/env bash
# Installe ou met à jour Youpii sur le VPS. À lancer en root depuis le dossier du dépôt cloné :
#   git clone https://github.com/ktekdesign/youpii-chatbot.git /opt/youpii/src
#   bash /opt/youpii/src/deploy/installer.sh
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
BASE=/opt/youpii

python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
  || { echo "Python 3.10 ou plus est nécessaire (Debian 12 / Ubuntu 22.04)."; exit 1; }
command -v python3 >/dev/null && python3 -m venv --help >/dev/null 2>&1 \
  || apt-get install -y python3-venv

# 1. Utilisateur système sans connexion
id youpii >/dev/null 2>&1 || useradd --system --home-dir "$BASE" --shell /usr/sbin/nologin youpii
mkdir -p "$BASE/donnees/versions" "$BASE/donnees/ssh"

# 2. Environnement Python et installation du paquet
[ -d "$BASE/venv" ] || python3 -m venv "$BASE/venv"
"$BASE/venv/bin/pip" install --quiet --upgrade pip
"$BASE/venv/bin/pip" install --quiet --upgrade "$SRC"

# 3. Clé SSH réservée à Youpii, acceptée par root seulement depuis ce serveur
KEY="$BASE/donnees/ssh/id_ed25519"
if [ ! -f "$KEY" ]; then
  ssh-keygen -q -t ed25519 -N "" -C "youpii@$(hostname)" -f "$KEY"
  mkdir -p /root/.ssh && chmod 700 /root/.ssh
  echo "from=\"127.0.0.1\" $(cat "$KEY.pub")" >> /root/.ssh/authorized_keys
  chmod 600 /root/.ssh/authorized_keys
fi
chown -R youpii:youpii "$BASE/donnees"
chmod 700 "$BASE/donnees" "$BASE/donnees/ssh"

# 4. Réglages (à remplir une fois)
if [ ! -f /etc/youpii.env ]; then
  install -m 600 -o root -g youpii "$SRC/deploy/youpii.env.exemple" /etc/youpii.env
  chmod 640 /etc/youpii.env
  echo ">> Remplissez /etc/youpii.env puis relancez : systemctl restart youpii"
fi

# 5. Service
install -m 644 "$SRC/deploy/youpii.service" /etc/systemd/system/youpii.service
systemctl daemon-reload
systemctl enable --now youpii
systemctl restart youpii
sleep 2
systemctl --no-pager --lines=5 status youpii || true
curl -fsS http://127.0.0.1:8000/api/config && echo && echo ">> Youpii répond sur 127.0.0.1:8000"
