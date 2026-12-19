# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0` (+ sync ISPConfig)  
**Statut :** sync + écriture Principal câblés in-repo. `resolve_site()` **reste fail-closed**. Aucun handler métier. Pas de déploiement VPS dans ce lot.

## État du câblage Principal

- `youpii-sync-principals` interroge ISPConfig (`sites_web_domain_get`) et écrit `/etc/youpii/principals.json` (0600 root).
- Modèle actuel : **un seul key-id** (`YOUPII_SSH_KEY_ID`) couvre tous les domaines actifs. `tenant_id` = key-id.
- Wrapper : avec `--key-id` → écrit le Principal → exécute encore `garde_ssh.py`.
- `resolve_site()` refuse toujours (`unix_map` non consommé).

## Recherche de source key-id → client_id

Recherche effectuée dans le code et les configurations existantes :
- Aucun champ natif ISPConfig n'associe une clé SSH (ou un key-id) à un `client_id`.
- Aucun fichier root-only, aucune table, aucune API existante ne fournit ce mapping.
- `provision.py` utilise `client_id` pour les opérations ISPConfig, mais ne le lie jamais à une identité SSH.

**Aucune source autoritative key-id → client_id n'a été trouvée. Aucun mapping supposé.**

## Conséquence

L'isolation entre deux clients ISPConfig distincts ne peut pas être prouvée avec le modèle actuel. Le sync ne filtre pas par `client_id`.

## Tests existants

- Isolation simulée entre deux key-id construits depuis des listes de domaines distinctes.
- `resolve_site` reste fail-closed.

## Hors périmètre

- Neutralisation de `garde_ssh`
- Levée du fail-closed `resolve_site`
- Déploiement production

**BLOCK** pour production. Aucune activation.
