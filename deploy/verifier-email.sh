#!/bin/sh
# Vérifie ce qui décide si les e-mails du serveur arrivent en boîte de réception ou en spam.
#   sh deploy/verifier-email.sh                 # le serveur : reverse DNS, listes noires
#   sh deploy/verifier-email.sh atelier.bj      # + un domaine : MX, SPF, DKIM, DMARC
# À lancer sur le VPS avant d'ouvrir aux clients, puis après chaque activation Pro.
set -u
command -v dig >/dev/null || apt-get install -y -qq dnsutils >/dev/null

ok() { echo "  OK   $1"; }
ko() { echo "  !!   $1"; PROBLEMES=$((PROBLEMES + 1)); }
PROBLEMES=0

IP=$(curl -4 -fsS -m 10 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')
echo "Serveur : $IP"

# 1. Reverse DNS (PTR) : doit donner le nom d'hôte du serveur de messagerie (YOUPII_MAIL_HOTE),
#    qui lui-même pointe vers cette IP. Se règle chez l'hébergeur (Contabo : panneau client > Reverse DNS).
PTR=$(dig +short -x "$IP" | sed 's/\.$//')
if [ -z "$PTR" ]; then
    ko "pas de reverse DNS (PTR) pour $IP : à régler chez l'hébergeur"
else
    RETOUR=$(dig +short A "$PTR" | tail -1)
    [ "$RETOUR" = "$IP" ] && ok "reverse DNS $IP -> $PTR -> $RETOUR" \
        || ko "reverse DNS $IP -> $PTR, mais $PTR pointe vers '${RETOUR:-rien}'"
fi
[ "$(hostname -f 2>/dev/null)" = "$PTR" ] && ok "nom d'hôte du serveur = $PTR" \
    || ko "nom d'hôte du serveur ($(hostname -f 2>/dev/null)) différent du reverse DNS ($PTR)"

# 2. Listes noires principales
INVERSE=$(echo "$IP" | awk -F. '{print $4"."$3"."$2"."$1}')
for liste in zen.spamhaus.org bl.spamcop.net b.barracudacentral.org dnsbl.sorbs.net; do
    if dig +short "$INVERSE.$liste" A | grep -q '^127\.'; then
        ko "IP listée sur $liste : demander le retrait (ou une autre IP à l'hébergeur)"
    else
        ok "absente de $liste"
    fi
done

# 3. Port 25 sortant (certains hébergeurs le bloquent par défaut)
if timeout 8 bash -c 'exec 3<>/dev/tcp/gmail-smtp-in.l.google.com/25' 2>/dev/null; then
    ok "port 25 sortant ouvert"
else
    ko "port 25 sortant fermé ou filtré : les e-mails ne partiront pas (demander l'ouverture à l'hébergeur)"
fi

# 4. Domaine (facultatif)
if [ $# -ge 1 ]; then
    D=$1
    SELECTEUR=${YOUPII_DKIM_SELECTOR:-default}
    echo "Domaine : $D"
    [ -n "$(dig +short MX "$D")" ] && ok "MX : $(dig +short MX "$D" | tr '\n' ' ')" || ko "pas de MX"
    dig +short TXT "$D" | grep -q 'v=spf1' && ok "SPF : $(dig +short TXT "$D" | grep v=spf1)" || ko "pas de SPF"
    dig +short TXT "$SELECTEUR._domainkey.$D" | grep -q 'v=DKIM1' && ok "DKIM ($SELECTEUR)" || ko "pas de DKIM ($SELECTEUR._domainkey.$D)"
    dig +short TXT "_dmarc.$D" | grep -q 'v=DMARC1' && ok "DMARC : $(dig +short TXT "_dmarc.$D")" || ko "pas de DMARC"
fi

echo
[ "$PROBLEMES" -eq 0 ] && echo "Tout est bon." || echo "$PROBLEMES point(s) à corriger."
