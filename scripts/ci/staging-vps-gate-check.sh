#!/usr/bin/env bash
# Read-only smoke against a STAGING host. Never creates or deletes gate files.
# Requires: STAGING_SSH_HOST, STAGING_SSH_USER, STAGING_SSH_KEY (private key PEM).
set -euo pipefail

: "${STAGING_SSH_HOST:?STAGING_SSH_HOST required}"
: "${STAGING_SSH_USER:?STAGING_SSH_USER required}"
: "${STAGING_SSH_KEY:?STAGING_SSH_KEY required}"

KEY_FILE="$(mktemp)"
cleanup() {
  rm -f -- "$KEY_FILE"
}
trap cleanup EXIT

umask 077
printf '%s\n' "$STAGING_SSH_KEY" >"$KEY_FILE"
chmod 600 "$KEY_FILE"

SSH=(
  ssh
  -i "$KEY_FILE"
  -o BatchMode=yes
  -o IdentitiesOnly=yes
  -o StrictHostKeyChecking=accept-new
  -o ConnectTimeout=15
  "${STAGING_SSH_USER}@${STAGING_SSH_HOST}"
)

echo "Staging host connectivity: ${STAGING_SSH_USER}@${STAGING_SSH_HOST}"
"${SSH[@]}" 'echo STAGING_SSH_OK; uname -a'

echo "Read-only inventory of /etc/youpii (no create/delete):"
"${SSH[@]}" 'ls -la /etc/youpii 2>/dev/null || echo "/etc/youpii missing"'

# Report gate presence; do not modify. CI must never lift prod gates.
# For an isolated staging host, gates may be ON for UAT experiments.
# For a shared prod host used as interim staging, operators must treat
# use-ssh-dispatcher / allow-resolve-site as operator-owned — CI only reports.
echo "Gate status (report only):"
"${SSH[@]}" 'bash -s' <<'REMOTE'
set -euo pipefail
for p in /etc/youpii/use-ssh-dispatcher /etc/youpii/allow-resolve-site; do
  if [[ -e "$p" ]]; then
    echo "PRESENT $p"
  else
    echo "ABSENT  $p"
  fi
done
# Refuse if this host looks like production-only naming without staging marker.
# Soft check: optional /etc/youpii/STAGING_HOST marker (recommended on isolated staging).
if [[ -e /etc/youpii/STAGING_HOST ]]; then
  echo "STAGING_HOST marker: present"
else
  echo "STAGING_HOST marker: absent (ok for interim shared VPS; prefer isolated staging)"
fi
REMOTE

echo "staging-vps-gate-check: PASS (read-only)"
