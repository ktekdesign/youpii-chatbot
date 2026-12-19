# Blocage définitif — Transport du Principal SSH

**Branche :** `security/ssh-command-dispatcher-p0`  
**Statut :** fail-closed. Aucun handler métier.

## Protections implémentées

- Fichier temporaire root-only par session
- dirfd + vérification parents (root, 0700, pas de bits spéciaux)
- Validation fichier : mode 0600, `st_nlink == 1`, pas de bits spéciaux, écriture non nulle
- Tous les `open` utilisent `O_CLOEXEC`
- Session ID généré uniquement côté wrapper
- `env -i` dans le wrapper
- Analyse des courses : un processus non privilégié ne peut pas substituer le fichier entre open et read

## Limites face aux processus privilégiés

Un processus root concurrent peut toujours remplacer ou supprimer le fichier entre l'ouverture et la lecture. Cette limite est intrinsèque : le transport ne protège pas contre un attaquant déjà root.

## Constats (sources existantes)

1. Aucune source authoritative existante ne permet de résoudre :
   - key-id / fingerprint SSH → tenant_id
   - tenant_id → sites autorisés + chemins Unix

2. ISPConfig est la source de vérité métier, mais nécessite des credentials et n'est pas consultable de façon sécurisée par le dispatcher.

3. Aucune configuration locale ne mappe une clé SSH à un tenant.

## Intégrations futures (non implémentées)

1. `command=` distinct par clé dans `authorized_keys` fournissant un key-id statique non contrôlable par le client.
2. Source serveur root-only (fichier ou socket) mapant key-id → tenant + sites.
3. Wrapper écrivant le Principal après authentification OpenSSH réussie.

Tant que ces trois éléments n'existent pas, `resolve_site()` reste fail-closed.

**BLOCK** pour merge et production.
