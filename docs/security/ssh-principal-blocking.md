# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0` (+ sync ISPConfig)  
**Statut :** sync + écriture Principal câblés in-repo. `resolve_site()` **reste fail-closed**. Aucun handler métier. Pas de déploiement VPS dans ce lot.

## État du câblage Principal

- `youpii-sync-principals` interroge ISPConfig (`sites_web_domain_get`, même API que `provision.py`) et écrit `/etc/youpii/principals.json` (0600 root). Pont key-id : `YOUPII_SSH_KEY_ID` dans `/etc/youpii.env` (pas un champ ISPConfig).
- Wrapper `youpi-ssh-garde` : avec `--key-id` (command= seulement) → lit le registre → `write_principal_for_session` → **exécute encore** `garde_ssh.py`.
- Sans `--key-id` : chemin legacy, aucun Principal écrit (ne fait pas confiance au client).
- Le dispatcher lit le Principal via `principal_transport.read_principal_once` lorsque `YOUPI_SESSION_ID` est présent.
- `resolve_site()` refuse toujours (`server-side site registry not available`) — **unix_map non consommé** même s'il est présent dans le JSON.

## Isolation multi-client (key-id → ISPConfig `client_id`) — Option 2

**Source désignée :** `/etc/youpii/keyid-client.map` (0600 root:root ; dir `/etc/youpii` 0700).  
Format : une ligne `key-id:client_id` (entier > 0). Pas d’autre map / env / table.

```text
Flux :
  provision.py  --client_add-->  upsert atomique key-id:client_id  -->  keyid-client.map
  youpii-sync-principals       -->  load map (fail-closed)         -->  filter domains by client_id
                               -->  principals.json (une entrée / key-id)
```

- Producteur : `provision.py` après `client_add` (`YOUPII_SSH_KEY_ID` obligatoire ; root-only sur le chemin prod).
- Consommateur : `principals_sync.main()` → `build_registry_isolated` (map absente / corrupt / vide → SyncError).
- Filtre : champ API `client_id` de `sites_web_domain_get` (pas colonne MySQL `web_domain.client_id`).
- Tests adversarial : isolation A/B + fail-closed absent/corrupt (`tests/test_keyid_client_map.py`).

### BLOCK — conditions de réouverture restantes

Le câblage Option 2 est in-repo. **Reste BLOCK** pour :

1. Présence réelle de la map sur le VPS (entrées root-only, pas seulement fixtures).
2. E2E staging 2 clés × 2 clients PASS (cross-tenant refusé).
3. Décisions **séparées** encore requises : cutover `garde_ssh`, levée `resolve_site`, deploy prod / `sshd` reload.

## Hors périmètre (ne pas faire sans E2E staging PASS + décision séparée)

- Déploiement VPS / `authorized_keys` / reload sshd
- Neutralisation de `garde_ssh`
- Levée du fail-closed `resolve_site`

**BLOCK** pour production jusqu'à preuve E2E staging PASS (+ map live peuplée).
