# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0` (+ sync ISPConfig)  
**Statut :** sync + écriture Principal câblés in-repo. `resolve_site()` **reste fail-closed**. Aucun handler métier. Pas de déploiement VPS dans ce lot.

## État du câblage Principal

- `youpii-sync-principals` interroge ISPConfig (`sites_web_domain_get`, même API que `provision.py`) et écrit `/etc/youpii/principals.json` (0600 root). Pont key-id : `YOUPII_SSH_KEY_ID` dans `/etc/youpii.env` (pas un champ ISPConfig).
- Wrapper `youpi-ssh-garde` : avec `--key-id` (command= seulement) → lit le registre → `write_principal_for_session` → **exécute encore** `garde_ssh.py`.
- Sans `--key-id` : chemin legacy, aucun Principal écrit (ne fait pas confiance au client).
- Le dispatcher lit le Principal via `principal_transport.read_principal_once` lorsque `YOUPI_SESSION_ID` est présent.
- `resolve_site()` refuse toujours (`server-side site registry not available`) — **unix_map non consommé** même s'il est présent dans le JSON.

## Isolation multi-client (key-id → ISPConfig `client_id`)

**BLOCK.** Aucune source root-only réelle (fichier 0600, colonne DB, champ ISPConfig) ne mappe un key-id Youpii vers un `client_id` ISPConfig. Le sync mono-clé actuel attache **tous** les vhosts actifs à `YOUPII_SSH_KEY_ID` — ce n’est pas une isolation multi-client.

Hunt VPS (2026-12-19) : `principals.json` sans `client_id` ; `web_domain` MySQL **sans** colonne `client_id` ; `client` / `shell_user` inutilisables pour ce rôle.

- Helpers fail-closed : `require_keyid_client_map` / `build_isolated_registry` (refuse si map absente).
- Tests adversarial skeleton : deux key-ids / deux `client_id` (map injectée en test seulement).
- Ne pas inventer de mapping ni brancher `main()` sur une source fictive.

Prérequis opérateur pour lever ce BLOCK : **créer et désigner** une source (fichier 0600, table+colonnes key-id↔client_id, ou API prouvée), puis câbler `build_isolated_registry` dessus.

## Hors périmètre (ne pas faire sans E2E staging PASS)

- Déploiement VPS / `authorized_keys` / reload sshd
- Neutralisation de `garde_ssh`
- Levée du fail-closed `resolve_site`

**BLOCK** pour production jusqu'à preuve E2E staging PASS (+ isolation multi-client si plusieurs clés d’automatisation).
