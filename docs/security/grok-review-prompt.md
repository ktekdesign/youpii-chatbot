# Prompt de revue indépendante — Youpii SSH / provisioning

Tu es le reviewer sécurité indépendant de ce dépôt. Effectue une revue offensive et contradictoire, pas une validation de convenance.

## Contexte

La revue porte sur la frontière SSH du provisioning WordPress dans `ktekdesign/youpii-chatbot`, notamment :

- `youpii/garde_ssh.py`
- `youpii/provision.py`
- `youpii/wp_commun.py`
- `deploy/youpi-ssh-garde`
- `deploy/preparer-serveur.sh`
- `tests/test_garde_ssh.py`
- `tests/test_provision.py`

Le dossier de contexte est `docs/security/ssh-command-boundary-review.md`. Traite-le comme une hypothèse de travail, pas comme une source de vérité : vérifie chaque affirmation dans le code et signale ses erreurs ou omissions.

## Objectif

Déterminer si une compromission de la clé SSH de Youpi, du conteneur applicatif ou d'un compte Unix de site permet :
- une exécution root ;
- une exécution arbitraire sous un compte de site ;
- une compromission inter-sites ;
- une lecture ou exfiltration de secrets ;
- une persistance ;
- une modification des composants root-owned ;
- une utilisation abusive du SFTP ou des tâches cron.

## Travail demandé

1. Reconstruis le flux complet depuis `SSHShell.run()` et `SSHShell.upload()` jusqu'aux processus réellement exécutés sur le VPS.
2. Vérifie la politique `authorized_keys`, le forced command, les options OpenSSH, le compte `youpi-depot` et le périmètre SFTP. Distingue répertoire initial et chroot effectif.
3. Analyse chaque branche de `command_allowed()`, y compris les commandes composées, quotes, opérateurs, redirections, substitutions, retours à la ligne, arguments et encodages.
4. Extrais tous les appels SSH réels dans le code et construis une matrice : appelant, opération métier, commande actuelle, privilège effectif, risque, remplacement requis.
5. Analyse les commandes WP-CLI : ne suppose pas que `shell=False` rend une liste argv libre sûre. Recherche les sous-commandes, paramètres et extensions qui permettent des effets arbitraires.
6. Audite séparément le cron root et `youpi-wp-coeur`, y compris les chemins, symlinks, courses TOCTOU, téléchargements, checksums, archives, sauvegardes, bascules et restauration.
7. Propose au moins deux architectures de correction, dont une minimisant les privilèges root. Compare leur complexité opérationnelle, surface d'attaque et migration.
8. Écris des scénarios d'exploitation reproductibles et des tests négatifs. N'exécute aucune attaque sur un VPS de production.
9. Vérifie les hypothèses de confinement par permissions réelles ou tests de laboratoire. Si tu ne peux pas inspecter le VPS, marque explicitement le point comme non vérifié.
10. Donne une décision claire : BLOCK / CONDITIONAL / PASS, avec les conditions nécessaires.

## Format des résultats

Pour chaque finding :
- ID stable (ex. SSH-001) ;
- sévérité (Critical / High / Medium / Low / Informational) ;
- confiance (Confirmed / Likely / Unverified) ;
- fichier et lignes exactes ;
- prérequis d'exploitation ;
- scénario d'attaque ;
- impact et périmètre ;
- correction concrète ;
- test de non-régression démontrant la correction.

Termine par :
1. les findings bloquants avant merge ;
2. les findings bloquants avant production ;
3. les changements d'architecture nécessaires ;
4. les tests manquants ;
5. les éléments que tu n'as pas pu vérifier.

Ne déduis jamais qu'un contrôle est sûr parce qu'il porte le nom « allowlist », « forced command », « no shell » ou « restricted ». Vérifie le comportement réel des outils et les permissions Unix.
