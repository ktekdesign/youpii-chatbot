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

## Checklist d'intégration finalisée

### 1. Provenance du key-id
- [ ] Chaque clé dans `authorized_keys` a un `command=` unique fournissant un key-id statique.
- [ ] Le key-id est fourni exclusivement par OpenSSH via `command=`, jamais par le client.
- [ ] Test négatif : un client ne peut pas forger ou modifier le key-id.

### 2. Source root-only et validation du mapping
- [ ] Une source root-only (fichier 0600 ou socket) mappe key-id → tenant + sites.
- [ ] La source valide le mapping avant de le fournir au wrapper.
- [ ] Test négatif : key-id inconnu, tenant désactivé ou site non autorisé → refus.

### 3. Liaison session / Principal et critères de refus
- [ ] Le wrapper écrit le Principal lié au session ID après authentification.
- [ ] Le dispatcher refuse si le session ID ne correspond pas au Principal lu.
- [ ] Test d'intégration bout-en-bout : key-id valide + session correcte → autorisation ; session incorrecte ou Principal absent → refus.

## Preuves manquantes

- Aucune preuve d'existence d'une source root-only key-id → tenant.
- Aucune preuve que `command=` par clé est configuré.
- Aucun test d'intégration bout-en-bout n'existe.

Tant que ces preuves n'existent pas, `resolve_site()` reste fail-closed.

## Limites restantes

- Processus root concurrent peut substituer le fichier.
- Absence de source authoritative key-id → tenant.

**BLOCK** pour merge et production.
