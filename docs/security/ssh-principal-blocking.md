# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** composant isolé clôturé. `resolve_site()` fail-closed. Aucun handler métier. Aucun registre fictif.

## État du câblage Principal

- Le dispatcher lit le Principal via `principal_transport.read_principal_once` lorsque `YOUPI_SESSION_ID` est présent.
- Le wrapper peut transmettre `--key-id` (via `command=` uniquement).
- `youpii-sync-principals` refuse d'écrire tant qu'aucune source d'autorité réelle n'est câblée.
- `resolve_site()` reste fail-closed (aucune map site→Unix authoritative).

## Constats VPS live (2026-12-19)

- Ancien chemin actif : `youpi-ssh-garde` → `garde_ssh.py`.
- Pas de `--key-id`.
- Transport/dispatcher absents du VPS.
- Aucune map key-id → tenant.

**Ne pas lever fail-closed ni neutraliser `garde_ssh` avant E2E staging PASS.**

**BLOCK** pour merge et production.
