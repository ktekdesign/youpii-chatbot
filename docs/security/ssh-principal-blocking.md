# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** composant isolé clôturé. `resolve_site()` fail-closed. Aucun handler métier. Aucun registre fictif.

## Constats VPS live (2026-12-19)

- Ancien chemin actif : `youpi-ssh-garde` → `garde_ssh.py`.
- Pas de `--key-id`.
- `dispatcher` et `principal_transport` absents du VPS.
- `/run/youpii/principals` absent.
- Aucune map key-id → tenant.

## Recherche de source d'autorité

Aucune source d'autorité réelle key-id / fingerprint → tenant → sites n'a été trouvée.

## État actuel

- Le wrapper génère un session ID côté serveur.
- Le wrapper ne transmet pas de Principal au dispatcher.
- Aucun mapping clé SSH → tenant → sites n'existe.

## Plan après désignation d'une source root-only réelle

1. Déployer transport + dispatcher.
2. Parser `--key-id` dans le wrapper.
3. Write/read Principal via le transport.
4. `resolve_site()` via le registre réel (ex. web_domain site→Unix seulement si choisi).
5. Mettre à jour `authorized_keys` avec `command=…--key-id`.

**Ne pas lever fail-closed ni neutraliser `garde_ssh` avant E2E staging PASS.**

## Limites restantes

- Processus root concurrent peut substituer le fichier.
- Absence de source authoritative.
- Transport non connecté sur le VPS.

**BLOCK** pour merge et production.
