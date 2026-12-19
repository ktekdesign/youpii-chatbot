# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0` (+ sync ISPConfig)  
**Statut :** sync + écriture Principal câblés in-repo. `resolve_site()` consomme `unix_map` derrière gate staging (`/etc/youpii/allow-resolve-site`, défaut OFF). Handlers métier minimaux : `site.inspect` + `site.prepare` (mêmes gates ; cross-tenant refuse).

## État du câblage Principal

- `youpii-sync-principals` interroge ISPConfig (`sites_web_domain_get`, même API que `provision.py`) et écrit `/etc/youpii/principals.json` (0600 root). Pont key-id : `YOUPII_SSH_KEY_ID` dans `/etc/youpii.env` (pas un champ ISPConfig).
- Wrapper `youpi-ssh-garde` : avec `--key-id` (command= seulement) → lit le registre → `write_principal_for_session` → backend selon cutover (défaut **OFF** → `garde_ssh.py`).
- Cutover contrôlé (prép, **non activé en prod**) : flag `/etc/youpii/use-ssh-dispatcher` et/ou `YOUPII_SSH_DISPATCHER_CUTOVER=1` → `ssh_dispatcher` **uniquement** si `--key-id` présent. Sans `--key-id` / switch OFF → legacy `garde_ssh`. Rollback = retirer flag/env ; `garde_ssh` **non** neutralisé.
- Sans `--key-id` : chemin legacy, aucun Principal écrit (ne fait pas confiance au client).
- Le dispatcher lit le Principal via `principal_transport.read_principal_once` lorsque `YOUPI_SESSION_ID` est présent.
- `resolve_site()` consomme `unix_map` du Principal **seulement** si le gate staging
  `/etc/youpii/allow-resolve-site` est présent ; sinon fail-closed
  (`server-side site registry not available`). Prod : ne pas créer ce flag.

## Isolation multi-client (key-id → ISPConfig `client_id`) — Option 2

**Source désignée :** `/etc/youpii/keyid-client.map` (0600 root:root ; dir `/etc/youpii` 0700).  
Format : une ligne `key-id:client_id` (entier > 0). Pas d’autre map / env / table.

```text
Flux :
  provision.py  --client_add-->  upsert atomique key-id:client_id  -->  keyid-client.map
  youpii-sync-principals       -->  load map (fail-closed)
                               -->  MySQL RO : web_domain.sys_groupid → sys_group.client_id
                               -->  croiser domain_id avec sites_web_domain_get
                               -->  principals.json (une entrée / key-id)
```

- Producteur : `provision.py` après `client_add` (`YOUPII_SSH_KEY_ID` obligatoire ; root-only sur le chemin prod).
- Consommateur : `principals_sync.main()` → `build_registry_isolated` (map absente / corrupt / vide → SyncError).
- Filtre ownership : jointure MySQL `sys_group` (compte RO localhost/socket) — **pas** champ API `client_id` (absent live) ni colonne `web_domain.client_id` (absente).
- Filtre `wd.server_id = YOUPII_ISPC_SERVER_ID` (défaut 1) — isole le nœud local en multi-serveur.
- `system_user` : vérifié via `pwd.getpwnam` avant écriture dans `unix_map` (absent → SyncError).
- Map : lock flock lecture/écriture ; réassignation `key-id` → autre `client_id` refusée (idempotent si même id).
- Fail-closed aussi si requête DB échoue ou 0 `domain_id` pour un `client_id` de la map.
- Tests adversarial : isolation A/B + fail-closed absent/corrupt/DB/server_id/system_user/reassign/concurrency (`tests/test_keyid_client_map.py`, `tests/test_principals_sync.py`).

### BLOCK — conditions de réouverture restantes

Le câblage Option 2 + filtre DB est in-repo. **Reste BLOCK** pour :

1. Présence réelle de la map sur le VPS (entrées root-only, pas seulement fixtures).
2. Compte MySQL RO `youpii_principals_ro` créé + secret `YOUPII_PRINCIPALS_DB_PASSWORD`
   via `youpi-secret` / coffre (systemd-creds → `/run/youpii/secrets` au boot ; hors chat).
3. E2E staging 2 clés × 2 clients PASS (cross-tenant refusé).
4. Décisions **séparées** encore requises : **activer** le cutover (flag/env) en staging puis prod, gate `allow-resolve-site` hors staging, deploy / `sshd` reload.
5. Code cutover (switch défaut OFF + tests E2E fixtures) est in-repo — **activation** VPS = décision séparée.

## Hors périmètre (ne pas faire sans E2E staging PASS + décision séparée)

- Déploiement VPS / `authorized_keys` / reload sshd
- **Activation** du cutover sur VPS (`use-ssh-dispatcher` / `YOUPII_SSH_DISPATCHER_CUTOVER=1`)
- Neutralisation permanente de `garde_ssh`
- Levée du gate `resolve_site` hors staging (`/etc/youpii/allow-resolve-site`)

**BLOCK** pour production jusqu'à preuve E2E staging PASS (+ map live peuplée).
Gate staging documenté : `touch /etc/youpii/allow-resolve-site` / rollback `rm -f`.
