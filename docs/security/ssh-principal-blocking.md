# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** composant isolé clôturé. `resolve_site()` fail-closed. Aucun handler métier. Aucun registre fictif.

## Cohérence code / documentation

- Code : transport implémenté, non connecté au dispatcher.
- Documentation : état actuel et limites alignés avec le code.
- Tests : 19/19 passent (tests adversariaux renforcés : JSON invalide, payload vide, symlink).

## État actuel

- Le wrapper génère un session ID côté serveur.
- Le wrapper ne transmet pas de Principal au dispatcher.
- Aucun mapping clé SSH → tenant → sites n'existe.

## Prérequis non satisfaits

Les éléments suivants sont absents du code et de la configuration actuelle :

1. **Provenance du key-id**  
   Aucun `command=` distinct par clé n'est configuré dans `authorized_keys`.

2. **Source root-only authoritative**  
   Aucune source existante (fichier ou socket) ne mappe key-id → tenant + sites.

3. **Liaison session / Principal**  
   Le wrapper n'écrit pas de Principal. Le dispatcher ne lit pas de Principal.

## Preuves attendues (sans inventer de source)

Pour lever le blocage, les preuves suivantes doivent exister :

- Preuve que chaque clé a un `command=` unique fournissant un key-id statique via OpenSSH.
- Preuve d'une source root-only existante validant le mapping key-id → tenant + sites.
- Preuve que le wrapper écrit le Principal lié au session ID et que le dispatcher le lit une seule fois.
- Tests négatifs et d'intégration bout-en-bout reproductibles.

**Aucune validation PASS ne sera ouverte tant que ces preuves n'existent pas.**

Tant que ces preuves n'existent pas, `resolve_site()` reste fail-closed.

## Limites restantes

- Processus root concurrent peut substituer le fichier.
- Absence de source authoritative key-id → tenant.

**BLOCK** pour merge et production.
