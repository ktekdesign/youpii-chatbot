# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0` (+ sync ISPConfig)  
**Statut :** sync + écriture Principal câblés in-repo. `resolve_site()` **reste fail-closed**. Aucun handler métier. Pas de déploiement VPS dans ce lot.

## État du câblage Principal

- `youpii-sync-principals` interroge ISPConfig (`sites_web_domain_get`) et écrit `/etc/youpii/principals.json` (0600 root).
- Wrapper : avec `--key-id` → écrit le Principal → exécute encore `garde_ssh.py`.
- Dispatcher lit le Principal via transport.
- `resolve_site()` refuse toujours (`unix_map` non consommé).

## Isolation ISPConfig A/B (tests d'intégration)

- `tests/test_ispconfig_isolation.py` : deux key-id distincts construits depuis des domaines ISPConfig produisent des `allowed_sites` disjoints.
- Un Principal A ne peut pas résoudre un site B (et inversement).
- `resolve_site` reste fail-closed même pour un site autorisé.

## Hors périmètre

- Neutralisation de `garde_ssh`
- Levée du fail-closed `resolve_site`
- Déploiement production

**BLOCK** pour production jusqu'à preuve E2E staging multi-tenant.
