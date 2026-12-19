# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0` (+ sync ISPConfig)  
**Statut :** sync + écriture Principal câblés in-repo. `resolve_site()` **reste fail-closed**. Aucun handler métier. Pas de déploiement VPS dans ce lot.

## État du câblage Principal

- `youpii-sync-principals` interroge ISPConfig (`sites_web_domain_get`, même API que `provision.py`) et écrit `/etc/youpii/principals.json` (0600 root). Pont key-id : `YOUPII_SSH_KEY_ID` dans `/etc/youpii.env` (pas un champ ISPConfig).
- Wrapper `youpi-ssh-garde` : avec `--key-id` (command= seulement) → lit le registre → `write_principal_for_session` → **exécute encore** `garde_ssh.py`.
- Sans `--key-id` : chemin legacy, aucun Principal écrit (ne fait pas confiance au client).
- Le dispatcher lit le Principal via `principal_transport.read_principal_once` lorsque `YOUPI_SESSION_ID` est présent.
- `resolve_site()` refuse toujours (`server-side site registry not available`) — **unix_map non consommé** même s'il est présent dans le JSON.

## Tests adversariaux multi-tenant

- `tests/test_ssh_multi_tenant.py` : un Principal du tenant A ne peut pas résoudre un site du tenant B.
- `resolve_site` reste fail-closed même pour un site présent dans `allowed_sites`.
- `handle()` refuse les requêtes cross-tenant et les sessions sans Principal.

## Hors périmètre (ne pas faire sans E2E staging PASS)

- Déploiement VPS / `authorized_keys` / reload sshd
- Neutralisation de `garde_ssh`
- Levée du fail-closed `resolve_site`

**BLOCK** pour production jusqu'à preuve E2E staging.
