# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** composant isolé clôturé. `resolve_site()` fail-closed. Aucun handler métier. Aucun registre fictif.

## Cohérence code / documentation

- Code : transport implémenté, non connecté au dispatcher.
- Documentation : état actuel et limites alignés avec le code.
- Tests : 21/21 passent (tests adversariaux : JSON invalide, payload vide, symlink, mode incorrect, structure non-dict).

## État actuel

- Le wrapper génère un session ID côté serveur.
- Le wrapper ne transmet pas de Principal au dispatcher.
- Aucun mapping clé SSH → tenant → sites n'existe.

## Prérequis non satisfaits

1. **Provenance du key-id** : aucun `command=` distinct par clé.
2. **Source root-only authoritative** : aucune source existante key-id → tenant + sites.
3. **Liaison session / Principal** : le wrapper n'écrit pas de Principal.

## Preuves attendues (sans inventer de source)

- Preuve que chaque clé a un `command=` unique fournissant un key-id statique via OpenSSH.
- Preuve d'une source root-only existante validant le mapping.
- Preuve que le wrapper écrit le Principal lié au session ID.
- Tests d'intégration bout-en-bout reproductibles.

**Aucune validation PASS ne sera annoncée tant que ces preuves n'existent pas.**

## Limites restantes (documentées)

- Un processus root concurrent peut toujours substituer le fichier entre open et read.
- Absence de source authoritative key-id → tenant.
- Le transport est prêt mais non connecté.

**BLOCK** pour merge et production.
