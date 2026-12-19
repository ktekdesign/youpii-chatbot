# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** composant isolé clôturé. `resolve_site()` fail-closed. Aucun handler métier. Aucun registre fictif.

## Cohérence code / documentation

- Code : transport implémenté, non connecté au dispatcher.
- Documentation : état actuel et limites alignés avec le code.
- Tests : 16/16 passent.

## État actuel

- Le wrapper génère un session ID côté serveur.
- Le wrapper ne transmet pas de Principal au dispatcher.
- Aucun mapping clé SSH → tenant → sites n'existe.

## Prérequis d'intégration (source d'autorité réelle)

Pour lever le blocage, une source d'autorité réelle (non inventée) doit fournir :

1. **Provenance du key-id**  
   Chaque clé dans `authorized_keys` doit avoir un `command=` unique fournissant un key-id statique, exclusivement via OpenSSH.

2. **Source root-only authoritative**  
   Une source existante et root-only (fichier 0600 ou socket) doit mapper key-id → tenant + sites. La source doit valider le mapping avant de le fournir.

3. **Liaison session / Principal**  
   Le wrapper doit écrire le Principal lié au session ID après authentification. Le dispatcher doit refuser si le session ID ne correspond pas.

## Critères de refus

- key-id inconnu, tenant désactivé ou site non autorisé → refus.
- Session incorrecte ou Principal absent → refus.

## Preuves manquantes

- Aucune source d'autorité réelle key-id → tenant n'existe dans le code ou la configuration actuelle.
- Aucun `command=` par clé n'est configuré.
- Aucun test d'intégration bout-en-bout n'existe.

Tant que ces preuves n'existent pas, `resolve_site()` reste fail-closed.

## Limites restantes

- Processus root concurrent peut substituer le fichier.
- Absence de source authoritative key-id → tenant.

**BLOCK** pour merge et production.
