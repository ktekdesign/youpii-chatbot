# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0` (+ sync ISPConfig)  
**Statut :** sync + écriture Principal câblés in-repo. `resolve_site()` **reste fail-closed**. Aucun handler métier. Pas de déploiement VPS dans ce lot.

## État du câblage Principal

- `youpii-sync-principals` interroge ISPConfig (`sites_web_domain_get`) et écrit `/etc/youpii/principals.json` (0600 root).
- Modèle actuel : **un seul key-id** (`YOUPII_SSH_KEY_ID`) couvre tous les domaines actifs retournés par ISPConfig. `tenant_id` = key-id.
- Wrapper : avec `--key-id` → écrit le Principal → exécute encore `garde_ssh.py`.
- `resolve_site()` refuse toujours (`unix_map` non consommé).

## Limitation multi-client

L'isolation entre **deux clients ISPConfig distincts** n'est pas prouvée par le modèle actuel, car :
- Aucun champ natif ISPConfig n'associe un key-id SSH à un `client_id`.
- Le sync actuel n'a pas de filtre `client_id` ; un key-id unique reçoit tous les domaines.

Pour prouver une isolation réelle A/B entre clients ISPConfig, il faudrait :
1. Une source root-only explicite mapant key-id → `client_id` ISPConfig.
2. Un filtre dans `build_registry_from_domains` sur `client_id`.
3. Des tests adversariaux avec deux key-id et deux `client_id` distincts.

**Cette source n'existe pas aujourd'hui. Aucune map inventée.**

## Tests existants

- `tests/test_ispconfig_isolation.py` : isolation entre deux key-id construits depuis des listes de domaines distinctes (modèle simulé).
- `resolve_site` reste fail-closed.

## Hors périmètre

- Neutralisation de `garde_ssh`
- Levée du fail-closed `resolve_site`
- Déploiement production

**BLOCK** pour production jusqu'à preuve d'isolation multi-client réelle.
