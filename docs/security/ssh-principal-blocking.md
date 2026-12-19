# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** composant isolé clôturé. `resolve_site()` fail-closed. Aucun handler métier. Aucun registre fictif.

## Recherche de source d'autorité

Recherche effectuée dans le code et les configurations existantes (authorized_keys, ISPConfig, fichiers root).  
**Aucune source d'autorité réelle key-id / fingerprint → tenant → sites n'a été trouvée.**

## Cohérence code / documentation

- Code : transport implémenté, non connecté au dispatcher.
- Documentation : état actuel et limites alignés avec le code.
- Tests : 21/21 passent.

## État actuel

- Le wrapper génère un session ID côté serveur.
- Le wrapper ne transmet pas de Principal au dispatcher.
- Aucun mapping clé SSH → tenant → sites n'existe.

## Prérequis non satisfaits

1. **Provenance du key-id** : aucun `command=` distinct par clé.
2. **Source root-only authoritative** : aucune source existante.
3. **Liaison session / Principal** : non connectée.

## Préparation E2E (sans lever fail-closed)

Structure préparée pour une intégration future :
- Le transport accepte un Principal uniquement s'il est écrit par le wrapper root.
- `resolve_site()` refuse systématiquement tant qu'aucune source d'autorité n'est injectée.
- Aucun test E2E n'est exécutable sans la source réelle.

**Aucune validation PASS ne sera annoncée tant que la source d'autorité réelle n'existe pas et que des tests E2E reproductibles n'ont pas été exécutés.**

## Limites restantes

- Processus root concurrent peut substituer le fichier.
- Absence de source authoritative.
- Transport non connecté.

**BLOCK** pour merge et production.
