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

## Checklist d'intégration (critères vérifiables)

### 1. `command=` distinct par clé
- [ ] Chaque clé dans `authorized_keys` a un `command=` unique fournissant un key-id statique.
- [ ] Le key-id n'est pas dérivable de `SSH_ORIGINAL_COMMAND` ni de variables client.
- [ ] Test négatif : un client ne peut pas forger un key-id différent.

### 2. Source root-only key-id → tenant + sites
- [ ] Une source existante (fichier root-only ou socket) mappe key-id → tenant + sites.
- [ ] La source n'est pas écrivable par un utilisateur non root.
- [ ] Test négatif : un key-id inconnu ou d'un autre tenant est rejeté.

### 3. Transmission authentifiée du Principal
- [ ] Le wrapper écrit le Principal via le transport après authentification OpenSSH.
- [ ] Le dispatcher lit le Principal une seule fois et le supprime.
- [ ] Test d'intégration : session ID + Principal corrects → résolution autorisée ; session incorrecte → refus.

## Preuves manquantes

- Aucune preuve d'existence d'une source root-only key-id → tenant.
- Aucune preuve que `command=` par clé est déjà configuré.
- Aucun test d'intégration bout-en-bout key-id / Principal / session n'existe encore.

Tant que ces preuves n'existent pas, `resolve_site()` reste fail-closed.

## Limites restantes

- Processus root concurrent peut substituer le fichier.
- Absence de source authoritative key-id → tenant.

**BLOCK** pour merge et production.
