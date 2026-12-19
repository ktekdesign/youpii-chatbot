#!/usr/bin/env bash
# Critical SSH isolation / cutover / resolve_site suite for UAT PR gates.
# Runs on GitHub-hosted runners only — no VPS, no secrets, no prod gates.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

export YOUPII_SSH_DISPATCHER_CUTOVER="${YOUPII_SSH_DISPATCHER_CUTOVER:-0}"

# Paths covering multi-client isolation, principals, cutover default-OFF, resolve_site gate.
PATHS=(
  tests/test_ssh_cutover.py
  tests/test_ssh_dispatcher.py
  tests/test_ssh_principal_bootstrap.py
  tests/test_resolve_site_unix_map.py
  tests/test_keyid_client_map.py
  tests/test_principals_sync.py
  tests/test_principal_transport.py
  tests/test_garde_ssh.py
  tests/test_coffre.py
)

echo "Running critical isolation suite:"
printf '  - %s\n' "${PATHS[@]}"

python -m pytest -q --tb=short "${PATHS[@]}"
echo "Isolation critical suite: PASS"
