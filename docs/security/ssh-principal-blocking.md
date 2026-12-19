# Socle transport Principal SSH — clôture formelle

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** composant isolé clôturé. `resolve_site()` fail-closed. Aucun handler métier.

## Cohérence code / documentation

- Code : transport implémenté, non connecté au dispatcher.
- Documentation : état actuel et limites alignés avec le code.
- Tests : 16/16 passent.

## État actuel

- Le wrapper génère un session ID côté serveur.
- Le wrapper ne transmet pas de Principal au dispatcher.
- Aucun mapping clé SSH → tenant → sites n'existe.

## Checklist d'intégration future

Pour connecter le transport, les trois éléments suivants doivent être présents :

- [ ] `command=` distinct par clé dans `authorized_keys` fournissant un key-id statique non contrôlable par le client.
- [ ] Source root-only (fichier ou socket) mapant key-id → tenant + sites.
- [ ] Wrapper écrivant le Principal via le transport après authentification OpenSSH, puis dispatcher le lisant.

Tant que ces cases ne sont pas cochées, `resolve_site()` reste fail-closed.

## Limites restantes

- Processus root concurrent peut substituer le fichier.
- Absence de source authoritative key-id → tenant.

**BLOCK** pour merge et production.
