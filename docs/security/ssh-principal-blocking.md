# Blocage définitif — Transport du Principal SSH

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** fail-closed. Aucun handler métier.

## Constats

1. Aucune source authoritative existante ne permet de résoudre :
   - key-id / fingerprint SSH → tenant_id
   - tenant_id → sites autorisés + chemins Unix

2. ISPConfig est la source de vérité métier (client_id, domain_id, system_user), mais :
   - nécessite des credentials
   - n'est pas consultable de façon sécurisée par le dispatcher sans surface supplémentaire

3. Aucune configuration locale (authorized_keys, fichiers root-only) ne mappe une clé SSH à un tenant.

## Transport implémenté (prêt mais non connecté)

- Fichier temporaire root-only par session
- dirfd + vérification parents (root, 0700, pas de bits spéciaux)
- Validation fichier : mode 0600, st_nlink == 1, pas de bits spéciaux, écriture non nulle
- Session ID généré uniquement côté wrapper
- env -i dans le wrapper

## Prérequis d'intégration (non implémentés)

1. `command=` distinct par clé dans `authorized_keys` fournissant un key-id statique non contrôlable par le client.
2. Source serveur root-only (fichier ou socket) mapant key-id → tenant + sites.
3. Wrapper écrivant le Principal après authentification OpenSSH réussie.

Tant que ces trois éléments n'existent pas, `resolve_site()` reste fail-closed.

**BLOCK** pour merge et production.
