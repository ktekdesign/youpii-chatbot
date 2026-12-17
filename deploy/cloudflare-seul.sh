#!/bin/sh
# Affiche les directives Apache qui n'acceptent que les visiteurs passant par Cloudflare,
# avec la liste officielle et à jour des adresses de Cloudflare.
#   sh deploy/cloudflare-seul.sh
# Puis coller le résultat à la fin de ISPConfig > Sites > (site du chat) > Options > « Apache Directives ».
# À relancer de temps en temps : Cloudflare change rarement ses adresses, mais cela arrive.
set -eu
v4=$(curl -fsSL https://www.cloudflare.com/ips-v4)
v6=$(curl -fsSL https://www.cloudflare.com/ips-v6)
echo "# --- Seulement via Cloudflare (liste du $(date +%Y-%m-%d)) ---"
echo "<Location />"
echo "  <RequireAny>"
echo "    Require local"
for ip in $v4 $v6; do
  echo "    Require ip $ip"
done
echo "  </RequireAny>"
echo "</Location>"
echo "# Let's Encrypt doit pouvoir valider le certificat du site"
echo "<Location /.well-known/>"
echo "  Require all granted"
echo "</Location>"
