# Socle transport Principal SSH — clôture

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** socle transport clôturé. `resolve_site()` fail-closed. Aucun handler métier.

## État actuel

- Le wrapper génère un session ID côté serveur.
- Le wrapper **ne transmet pas encore** de Principal au dispatcher.
- Aucun mapping clé SSH → tenant → sites n'existe ni n'a été inventé.
- Le transport (fichier temporaire root-only) est implémenté et testé, mais non connecté.

## Protections implémentées

- dirfd + vérification parents (root, 0700, pas de bits spéciaux)
- Validation fichier : mode 0600, `st_nlink == 1`, pas de bits spéciaux, écriture non nulle
- `O_CLOEXEC` obligatoire (échec explicite si indisponible)
- Session ID généré uniquement côté wrapper
- `env -i` dans le wrapper
- Tests adversariaux : accès non-root, substitutions, échecs de permissions

## Hypothèse de confiance sur /run

`/run` est un tmpfs root-owned monté par systemd. Un utilisateur non root ne peut pas le substituer. Les parents doivent être créés root 0700 par le wrapper.

## Limites restantes

- Un processus root concurrent peut toujours substituer le fichier.
- Aucune source authoritative pour key-id → tenant → sites.

## Critères d'intégration future (séparés)

Pour lever le blocage, les trois éléments suivants doivent exister :

1. `command=` distinct par clé dans `authorized_keys` fournissant un key-id statique non contrôlable par le client.
2. Source serveur root-only (fichier ou socket) mapant key-id → tenant + sites.
3. Wrapper écrivant le Principal (via le transport) après authentification OpenSSH réussie, puis le dispatcher le lisant.

Tant que ces trois éléments n'existent pas, `resolve_site()` reste fail-closed.

**BLOCK** pour merge et production.
