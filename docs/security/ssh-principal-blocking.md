# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** composant isolé clôturé. `resolve_site()` fail-closed. Aucun handler métier. Aucun registre fictif.

## Constats VPS live (2026-12-19)

- Ancien chemin actif : `youpi-ssh-garde` → `garde_ssh.py`.
- Pas de `--key-id`.
- `dispatcher` et `principal_transport` absents du VPS.
- `/run/youpii/principals` absent.
- Aucune map key-id → tenant.

## Ajouts préparés (non déployés)

- `deploy/youpii-sync-principals` : script root-only qui refuse d'écrire un registre vide.
- `deploy/youpi-ssh-garde` : parse `--key-id` fourni uniquement via `command=`.

## Plan après désignation d'une source root-only réelle

1. Adapter `youpii-sync-principals` pour interroger la source réelle.
2. Déployer transport + dispatcher + script de sync.
3. Mettre à jour `authorized_keys` avec `command=…--key-id`.
4. Faire écrire le Principal par le wrapper et le lire par le dispatcher.

**Ne pas lever fail-closed ni neutraliser `garde_ssh` avant E2E staging PASS.**

**BLOCK** pour merge et production.
