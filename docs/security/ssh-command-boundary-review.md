# Revue de sécurité — frontière SSH et commandes de provisioning

**Statut :** dossier de revue / conception, pas une correction déployée.  
**Branche :** `security/ssh-command-dispatcher-design`  
**Reviewer indépendant prévu :** Grok.

## 1. Résumé exécutif

Le contrôle de commandes SSH actuel n'est pas une frontière d'autorisation suffisante.

Dans `youpii/garde_ssh.py`, `command_allowed()` accepte tout segment dont les quatre premiers tokens sont :

```text
sudo -u webN --
```

Le reste de la commande n'est pas limité. Si le contrôle réussit, `main()` exécute la chaîne originale avec `/bin/sh -c`. Une commande arbitraire peut donc s'exécuter sous l'identité du compte Unix du site concerné.

Ce n'est pas nécessairement une élévation directe vers root, mais c'est une exécution de code arbitraire dans le contexte d'un site client. Selon les permissions et secrets présents dans ce contexte, l'impact peut inclure la compromission du site, la lecture ou modification de ses fichiers, l'accès à sa configuration WordPress et à ses identifiants de base de données, et une persistance dans son espace.

**Ne pas considérer le préfixe `sudo -u webN --` comme une allowlist.**

## 2. Chemin d'exécution confirmé

1. `youpii/provision.py` construit des commandes shell et les envoie via `Shell.run`.
2. Le serveur reçoit une commande SSH originale.
3. `youpii/garde_ssh.py` lit `SSH_ORIGINAL_COMMAND`.
4. `command_allowed()` tokenize la chaîne et autorise le préfixe `sudo -u webN --` sans analyser l'exécutable ni ses arguments.
5. `main()` transmet ensuite la chaîne complète à `/bin/sh -c`.

Le client SSH `SSHShell` utilise `ssh_user="root"` par défaut. Le déploiement prévoit une clé dédiée dans `/root/.ssh/authorized_keys`, avec `restrict`, une restriction `from=` et `command="/usr/local/bin/youpi-ssh-garde"`. Le wrapper délègue les commandes ordinaires au garde Python. La clé est donc une identité root fortement contrainte par le forced command ; la qualité de cette contrainte est critique.

Le garde-fou traite donc les segments privilégiés root avec des expressions régulières, mais délègue sans restriction les commandes lancées comme utilisateur de site.

## 3. SFTP : restriction de répertoire à confirmer

`deploy/youpi-ssh-garde` reconnaît les demandes SFTP et lance `sftp-server` après `setpriv` sous l'utilisateur `youpi-depot`, avec `-d /tmp`. Le compte est créé sans home et avec un shell `nologin`, ce qui réduit ses possibilités.

**Point important : `sftp-server -d /tmp` définit le répertoire de départ, pas un chroot.** Ce paramètre ne confine pas à lui seul le client SFTP dans `/tmp`. Les accès restent soumis aux permissions Unix de `youpi-depot`, mais le client peut potentiellement parcourir les chemins lisibles et écrire dans tout emplacement où ce compte dispose de droits. Il faut vérifier les permissions réelles du VPS et ne pas décrire cette configuration comme « limité à /tmp » sans confinement supplémentaire.

La fonction `SSHShell.upload()` utilise SFTP et reçoit un chemin distant ; il faut donc valider côté serveur le nom, le répertoire de destination, le type et la taille du fichier, et éviter qu'un client puisse choisir un chemin arbitraire.

**Recommandation à faire valider :** utiliser un chroot SFTP réellement configuré (avec les contraintes de propriétaire requises par OpenSSH) ou remplacer le dépôt SFTP par une opération de dépôt dédiée qui écrit uniquement dans un répertoire fixe, avec nom de fichier généré côté serveur. Ajouter des tests d'accès par `..`, chemins absolus, liens symboliques et destinations existantes.

## 4. Familles d'opérations existantes à préserver

L'analyse des appels dans `provision.py`, des tests de provisioning et du script de cœur commun montre que la migration doit couvrir au minimum :

- Tests de présence et de type de fichiers/répertoires.
- Création des répertoires du site et permissions.
- Création atomique de fichiers WordPress à partir de données stdin.
- Exécution de WP-CLI avec un ensemble important de sous-commandes.
- Détection du binaire PHP avec mysqli.
- Installation/extraction d'une archive de thème.
- Configuration WordPress : installation, options, langue, thème, utilisateur applicatif.
- Lecture de paramètres WordPress et contrôles de santé.
- Opérations MariaDB pour limiter les connexions.
- Sites WordPress classiques et sites utilisant le cœur WordPress partagé.

Les tests existants vérifient actuellement plusieurs commandes shell exactes, notamment des appels `sudo -u webN -- sh -c`. Une migration du protocole devra donc réécrire les tests et pas simplement modifier la regex.

## 5. Architecture cible à faire valider

Remplacer l'autorisation de chaînes shell par un protocole structuré et fermé.

Flux proposé :

```text
Provisioner Python
    |
    | SSH forced command + JSON strict sur stdin
    v
Dispatcher fixe, root-owned, non modifiable par l'application
    |
    +-- validation du schéma et de l'opération
    +-- validation du site et de son identité Unix
    +-- validation des chemins canoniques et des symlinks
    +-- exécution de programmes fixes avec argv (shell=False)
    +-- retour structuré, sans réinterpréter de shell
```

Le dispatcher ne doit pas recevoir une commande, un chemin d'exécutable, une ligne shell ou un fragment de script arbitraire. Il reçoit un identifiant d'opération fermé et des paramètres typés.

### Principes obligatoires

- Refuser toute opération inconnue et tout champ supplémentaire.
- Ne jamais accepter un exécutable arbitraire, un interpréteur, un argument libre ou une commande shell.
- Utiliser `subprocess.run([...], shell=False)` avec des chemins d'exécutables fixes.
- Valider les identifiants de site comme des entiers/formats stricts, puis résoudre côté serveur l'association client/site/utilisateur.
- Ne pas faire confiance au `webN` fourni par le client comme preuve d'autorisation.
- Résoudre les chemins avec des règles de confinement ; refuser les symlinks là où ils ne sont pas explicitement nécessaires.
- Vérifier propriétaire, groupe, type de fichier et permissions avant les opérations sensibles.
- Écrire les fichiers via un descripteur ou un fichier temporaire dans le même répertoire, puis remplacement atomique ; appliquer les permissions après validation.
- Garder les secrets sur stdin ou dans un canal dédié ; ne jamais les placer dans argv, logs ou messages d'erreur.
- Limiter taille des payloads, temps d'exécution, sortie stdout/stderr et nombre d'opérations.
- Journaliser l'identifiant d'opération, le site résolu, le résultat et un identifiant de corrélation, sans contenu secret.
- Le protocole doit être versionné et documenté.

## 6. WP-CLI : point de conception délicat

WP-CLI est extensible : permettre un tableau argv libre revient à autoriser une surface de commandes très large, même avec `shell=False`.

Il faut définir un catalogue explicite de sous-commandes, avec schémas et contraintes par opération. Les valeurs d'options doivent être validées selon leur type et leur usage. Ne pas résoudre le problème en acceptant simplement `wp <arguments>` depuis le client.

L'exécution doit toujours fixer côté serveur :
- le binaire PHP approuvé ;
- le chemin du binaire WP-CLI ;
- le site et son répertoire ;
- l'utilisateur Unix dérivé de l'association serveur ;
- les variables d'environnement nécessaires ;
- le répertoire courant.

Le catalogue doit couvrir les commandes effectivement utilisées par le provisionnement, sans ouvrir des sous-commandes d'administration non nécessaires.

## 7. Déploiement et privilèges à vérifier

`deploy/preparer-serveur.sh` installe des composants root-owned, dont `/usr/local/sbin/youpi-wp-coeur`, ainsi qu'un cron root. Le script `youpi-wp-coeur` exécute certaines opérations WordPress sous le compte du site et gère le cœur partagé.

Cette surface doit faire l'objet d'une revue distincte :
- vérifier qui peut invoquer le script et par quel canal ;
- vérifier les permissions et propriétaires de tous les composants ;
- vérifier le comportement des liens symboliques et les courses TOCTOU ;
- vérifier les téléchargements, les sommes de contrôle et l'extraction d'archives ;
- vérifier les sauvegardes, la restauration et la bascule de version ;
- vérifier que les arguments de version ne peuvent pas influencer les chemins ou commandes au-delà du format attendu.

Le garde SSH actuel refuse explicitement l'appel direct à `youpi-wp-coeur basculer`, mais cela ne constitue pas à lui seul une revue de sécurité du script root.

## 8. Tests d'exploitation et critères d'acceptation

### Tests négatifs obligatoires

- Le garde SSH refuse toute commande shell brute, y compris `id`, `sh -c`, `python -c`, `php -r`, `env`, `find`, `tar`, `curl` et `wp` envoyés comme texte libre.
- Le garde SSH refuse toute forme de `sudo -u webN -- ...` en tant que commande libre.
- Le protocole refuse les opérations inconnues, champs inconnus, types erronés, valeurs trop longues et payloads surdimensionnés.
- Le protocole refuse les chemins absolus non autorisés, traversées `..`, symlinks et chemins qui sortent du répertoire du site.
- Un identifiant de site ne peut pas être remplacé par celui d'un autre client.
- Les données de fichier ne peuvent pas injecter de commande, même avec quotes, retours à la ligne, caractères Unicode ou métacaractères.
- Une erreur de WP-CLI ne divulgue ni secrets ni contenu de configuration.
- Les opérations expirées ou annulées ne laissent pas de processus orphelins ni de fichiers partiellement écrits.
- Les opérations de thème refusent les archives malformées, chemins d'extraction dangereux, liens symboliques et bombes d'archives.

### Tests de non-régression obligatoires

- Provisioning classique complet.
- Provisioning avec cœur WordPress partagé.
- Mise à jour idempotente d'un site existant.
- Écriture et permissions de `wp-config.php`.
- Installation du thème.
- Création de l'utilisateur applicatif et de son mot de passe.
- Détection PHP/mysqli et limites de base de données.
- Échecs réseau, délais dépassés, reprise et nettoyage.
- Suite complète pytest.

### Vérification staging obligatoire

Exécuter sur un VPS de staging avec un compte/site de test :
1. provisioning d'un nouveau site ;
2. provisionning répété ;
3. test de chaque opération du catalogue ;
4. tentative d'accès croisé à un second site ;
5. tentative d'écriture hors du site ;
6. vérification des journaux et des permissions finales.

Aucune affirmation de sécurité production ne doit être faite sur la seule base de tests unitaires.

## 9. Questions explicites pour Grok

1. Le modèle de menace couvre-t-il la compromission de la clé SSH, du conteneur applicatif et d'un compte Unix de site ?
2. Le dispatcher root fixe constitue-t-il une frontière minimale et vérifiable, ou une architecture sans privilège root serait-elle préférable ?
3. Le modèle d'identité du site est-il résistant à l'usurpation d'un identifiant `webN` ?
4. Le catalogue WP-CLI proposé est-il suffisamment fermé ? Quelles sous-commandes ou options restent dangereuses ?
5. Les contrôles de chemins résistent-ils aux symlinks, hardlinks, bind mounts et courses TOCTOU ?
6. Le protocole stdin est-il strictement délimité et résistant aux payloads malformés ou rejoués ?
7. Quelles opérations doivent être séparées entre un helper root et un worker non privilégié ?
8. Quels tests d'exploitation supplémentaires sont nécessaires avant merge ?
9. Existe-t-il une voie de compromission via le cron root ou `youpi-wp-coeur` indépendante du garde SSH ?
10. Quels findings doivent bloquer la mise en production ?

## 10. État actuel et limites de cette revue

- Le bypass de préfixe dans `garde_ssh.py` est confirmé par lecture du code.
- Le chemin d'exécution par `/bin/sh -c` est confirmé.
- L'identité SSH par défaut root et le forced-command prévu sont confirmés dans le client et le script de déploiement.
- Le SFTP utilise un compte distinct, mais `-d /tmp` ne constitue pas un confinement chroot ; l'exposition effective dépend des permissions Unix du VPS.
- Les familles d'appels du provisionnement sont identifiées, mais le catalogue opérationnel complet doit être extrait et vérifié avant implémentation.
- Aucune modification du garde SSH n'est incluse dans ce document.
- Aucun test d'exploitation n'a encore été exécuté sur le VPS.
- Aucun résultat de test complet ni validation staging n'est revendiqué.
