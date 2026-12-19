# Socle transport Principal SSH — clôture BLOCK formelle

**Branche :** `security/ssh-command-dispatcher-p0` (+ sync ISPConfig)  
**Statut :** **BLOCK**. `resolve_site()` fail-closed. Aucun handler métier. Aucun contournement.

## Absence de source autoritative

Recherche effectuée dans le code et les configurations existantes :
- Aucun champ natif ISPConfig n'associe une clé SSH (ou un key-id) à un `client_id`.
- Aucun fichier root-only, aucune table, aucune API existante ne fournit ce mapping.
- `provision.py` utilise `client_id` pour les opérations ISPConfig, mais ne le lie jamais à une identité SSH.

**Aucune source key-id → client_id n'a été trouvée. Aucun mapping inventé.**

## Preuves manquantes

Pour lever le BLOCK, les preuves suivantes doivent exister :
1. Une source root-only réelle et vérifiable mapant key-id → `client_id` ISPConfig.
2. Un filtre dans `build_registry_from_domains` limitant les domaines au `client_id` du key-id.
3. Des tests adversariaux reproductibles avec deux key-id et deux `client_id` distincts prouvant l'isolation.
4. E2E staging multi-tenant PASS.

## Conditions de réouverture

Le BLOCK peut être réévalué uniquement si :
- La source key-id → client_id est désignée et vérifiée (pas supposée).
- Les tests d'isolation multi-client passent.
- Une revue attaquant indépendante confirme l'isolation.

## État actuel

- Sync ISPConfig → `principals.json` câblé (single key-id).
- Principal write/read_once validé en E2E oneshot.
- `resolve_site()` fail-closed.
- `garde_ssh` non neutralisé.

**Aucun contournement. BLOCK maintenu.**
