# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0` (+ sync ISPConfig)  
**Statut :** sync + écriture Principal câblés in-repo. `resolve_site()` **reste fail-closed**. Aucun handler métier. Pas de déploiement VPS dans ce lot.

## État du câblage Principal

- `youpii-sync-principals` interroge ISPConfig (`sites_web_domain_get`, même API que `provision.py`) et écrit `/etc/youpii/principals.json` (0600 root). Pont key-id : `YOUPII_SSH_KEY_ID` dans `/etc/youpii.env` (pas un champ ISPConfig).
- Wrapper `youpi-ssh-garde` : avec `--key-id` (command= seulement) → lit le registre → `write_principal_for_session` → backend selon cutover (défaut **OFF** → `garde_ssh.py`).
- Cutover contrôlé (prép, **non activé en prod**) : flag `/etc/youpii/use-ssh-dispatcher` et/ou `YOUPII_SSH_DISPATCHER_CUTOVER=1` → `ssh_dispatcher` **uniquement** si `--key-id` présent. Sans `--key-id` / switch OFF → legacy `garde_ssh`. Rollback = retirer flag/env ; `garde_ssh` **non** neutralisé.
- Sans `--key-id` : chemin legacy, aucun Principal écrit (ne fait pas confiance au client).
- Le dispatcher lit le Principal via `principal_transport.read_principal_once` lorsque `YOUPI_SESSION_ID` est présent.
- `resolve_site()` refuse toujours (`server-side site registry not available`) — **unix_map non consommé** même s'il est présent dans le JSON.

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
- Fail-closed aussi si requête DB échoue ou 0 `domain_id` pour un `client_id` de la map.
- Tests adversarial : isolation A/B + fail-closed absent/corrupt/DB (`tests/test_keyid_client_map.py`, `tests/test_principals_sync.py`).

### BLOCK — conditions de réouverture restantes

Le câblage Option 2 + filtre DB est in-repo. **Reste BLOCK** pour :

1. Présence réelle de la map sur le VPS (entrées root-only, pas seulement fixtures).
2. Compte MySQL RO `youpii_principals_ro` créé + secret `YOUPII_PRINCIPALS_DB_PASSWORD`
   via `youpi-secret` / coffre (systemd-creds → `/run/youpii/secrets` au boot ; hors chat).
3. E2E staging 2 clés × 2 clients PASS (cross-tenant refusé).
4. Décisions **séparées** encore requises : **activer** le cutover (flag/env) en staging puis prod, levée `resolve_site`, deploy / `sshd` reload.
5. Code cutover (switch défaut OFF + tests E2E fixtures) est in-repo — **activation** VPS = décision séparée.

## Hors périmètre (ne pas faire sans E2E staging PASS + décision séparée)

- Déploiement VPS / `authorized_keys` / reload sshd
- **Activation** du cutover sur VPS (`use-ssh-dispatcher` / `YOUPII_SSH_DISPATCHER_CUTOVER=1`)
- Neutralisation permanente de `garde_ssh`
- Levée du fail-closed `resolve_site`

**BLOCK** pour production jusqu'à preuve E2E staging PASS (+ map live peuplée).
