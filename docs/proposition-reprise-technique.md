# Youpii — proposition de reprise technique et de sécurisation

> **Objet :** établir pourquoi une reprise technique structurée est nécessaire, ce qu'il faut préserver et comment réduire les risques sans réécriture inutile.  
> **Nature :** revue statique ciblée du dépôt GitHub, complétée par l'examen de la configuration de déploiement et des mécanismes SSH. Ce document n'est ni un pentest, ni une certification, ni un audit du VPS en production.

## 1. Décision proposée

Nous recommandons de confier la prochaine étape de Youpii à une équipe responsable à la fois de la sécurité, de la fiabilité opérationnelle et de la livraison produit.

La proposition n'est pas de jeter le travail existant. Le dépôt contient déjà des actifs utiles : parcours conversationnel, modèles typés, génération de plans, catalogue fermé de sections, rendu Gutenberg déterministe, intégration WordPress, versionnement et premières intégrations d'infrastructure.

Le besoin est maintenant de transformer ces composants en une plateforme que l'on peut exploiter et faire évoluer avec des garanties vérifiables.

**La valeur de la reprise :** conserver ce qui fonctionne, fermer les chemins d'escalade les plus sensibles, établir des contrats d'autorisation explicites et rendre les opérations de provisionnement reprenables et auditables.

## 2. Pourquoi une reprise est justifiée

### 2.1 Frontière SSH trop permissive — constat confirmé dans le code

Dans `youpii/garde_ssh.py`, la politique accepte une commande générique de la forme :

```sh
sudo -u webN -- <programme et arguments>
```

Le contrôle vérifie l'identité de l'utilisateur `webN` et la structure de la commande, mais ne restreint pas le programme ni ses arguments à un catalogue fermé d'opérations WordPress.

Exécuter un programme sous l'utilisateur d'un site réduit certains privilèges par rapport à root, mais ne rend pas ce programme intrinsèquement sûr. Cet utilisateur peut accéder aux ressources de son site et exécuter les programmes disponibles avec ses droits.

**Impact potentiel :** si l'application, sa clé SSH ou un composant qui construit les commandes est compromis, le périmètre d'action peut dépasser les opérations métier réellement nécessaires.

**Décision recommandée :** remplacer cette règle par des opérations typées (par exemple `wp_install`, `wp_update_content`, `wp_verify_site`) dont le serveur valide lui-même le nom, les arguments, le site cible et les préconditions. Aucun shell générique ne doit être exposé à l'agent.

### 2.2 Le conteneur applicatif partage le réseau de l'hôte — constat confirmé

Le `docker-compose.yml` utilise `network_mode: host` pour permettre à Youpi d'accéder aux services locaux ISPConfig et SSH.

Ce choix répond à une contrainte d'intégration documentée, mais réduit l'isolation réseau du conteneur. Il ne faut pas le supprimer brutalement : les dépendances locales doivent d'abord être remplacées par des points d'accès privés et contrôlés.

**Décision recommandée :** introduire une passerelle d'administration à privilèges minimaux, puis migrer l'API et les workers vers des réseaux Docker dédiés. Redis doit rester privé et inaccessible depuis l'extérieur.

### 2.3 Les responsabilités sensibles doivent être séparées

L'application dialogue avec plusieurs systèmes ayant des niveaux de privilèges différents : ISPConfig, SSH, WordPress, Cloudflare et le fournisseur de paiement.

Si ces accès sont tous disponibles au même processus, une compromission de ce processus peut exposer plusieurs domaines de confiance.

**Décision recommandée :** séparer l'API conversationnelle, les workers, le navigateur de capture et l'adaptateur de provisionnement. Les secrets ne doivent être montés que dans le composant qui en a besoin.

### 2.4 L'isolation multi-client doit être prouvée

Les identifiants de session ne constituent pas une autorisation. Toute opération portant sur une session, un site, un domaine, un paiement, un fichier ou une tâche doit vérifier l'identité authentifiée et le tenant propriétaire de la ressource.

La revue statique initiale ne suffit pas à conclure que toutes les routes présentent une faille. Il s'agit d'un contrôle obligatoire avant une exploitation SaaS.

**Décision recommandée :** ajouter des tests négatifs automatisés entre deux tenants, y compris sur les accès indirects et les opérations asynchrones.

### 2.5 La capture de sites de référence nécessite une sandbox dédiée

La configuration du navigateur de capture doit être revue, notamment l'utilisation de Chromium avec `--no-sandbox` déjà relevée lors de la revue précédente.

Le contenu fourni par un client ou chargé depuis un site tiers doit être considéré comme non fiable.

**Décision recommandée :** exécuter la capture dans un conteneur éphémère sans secrets, sans volume client, avec egress contrôlé, limites CPU/mémoire/PID et destruction après traitement.

### 2.6 Le provisionnement doit résister aux interruptions

La création d'un site mobilise plusieurs systèmes externes. Une coupure après la création du site ISPConfig mais avant la configuration WordPress peut laisser des ressources partielles. Une relance aveugle peut créer des doublons ou aggraver l'incohérence.

La revue actuelle ne démontre pas que tous ces cas sont déjà mal gérés ; elle identifie une exigence d'architecture à formaliser et à tester.

**Décision recommandée :** conserver l'état du workflow dans une base durable, avec étapes, clés d'idempotence, tentatives, résultats, réconciliation et procédures de reprise. Redis ne doit pas être la seule source de vérité.

## 3. Ce qu'il faut préserver

Une reprise responsable protège les investissements existants. Les composants suivants constituent une base à évaluer et améliorer, pas à réécrire par principe :

- l'interview conversationnelle et la collecte du besoin ;
- les modèles Pydantic et la structure du plan de site ;
- la génération et la modification contrôlée du plan ;
- le catalogue fermé de types de sections ;
- le rendu déterministe en blocs Gutenberg ;
- l'intégration WordPress et la gestion des pages ;
- le versionnement et les mécanismes de retour arrière ;
- les intégrations existantes avec les fournisseurs IA, images, DNS, hébergement et paiement.

Une migration de framework ou une réécriture complète n'est pas justifiée par les constats actuels.

## 4. Plan de reprise proposé

### Phase 0 — Cadrage et accès contrôlé

**Livrables**
- inventaire des environnements, comptes techniques, secrets et dépendances ;
- cartographie des flux réseau et des privilèges ;
- confirmation des versions déployées et des différences avec le dépôt ;
- sauvegarde vérifiée avant toute modification ;
- registre des risques avec preuves, impact, propriétaire et statut.

**Critère de sortie :** périmètre et accès validés, environnement de test isolé disponible, procédure de retour arrière documentée.

### Phase 1 — Réduction des risques critiques

**Travaux**
- remplacer l'autorisation SSH générique par des opérations fermées ;
- limiter la clé et le compte SSH aux seules opérations nécessaires ;
- vérifier les permissions réelles des utilisateurs de sites et les règles sudo ;
- tester l'isolation entre tenants ;
- revoir les secrets, journaux, routes sensibles et contrôles d'accès ;
- isoler la navigation/capture de sites externes.

**Critères de sortie**
- les commandes arbitraires sont refusées côté serveur ;
- les tests d'accès inter-tenant échouent de manière sûre ;
- aucun secret n'apparaît dans les logs ou réponses API de test ;
- les scénarios de capture non fiable n'ont pas accès aux secrets ni aux volumes de production.

### Phase 2 — Fiabilité du workflow

**Travaux**
- persister les jobs et étapes de provisionnement ;
- introduire idempotence et réconciliation ;
- définir les états d'échec, de reprise, d'annulation et de compensation ;
- sécuriser les transitions paiement/commande/provisionnement ;
- auditer les événements métier et techniques.

**Critères de sortie**
- une interruption simulée à chaque étape peut être reprise sans double création ;
- les webhooks rejoués ne produisent pas de double effet ;
- chaque opération est traçable et liée à un tenant et à une autorisation.

### Phase 3 — Industrialisation et exploitation

**Travaux**
- séparer API, workers, sandbox et adaptateurs privilégiés ;
- remplacer progressivement le réseau hôte ;
- durcir les images et les politiques de conteneurs ;
- compléter CI avec tests d'autorisation, dépendances, secrets et images ;
- valider monitoring, alertes, sauvegarde et restauration.

**Critères de sortie**
- déploiement reproductible sur environnement de staging ;
- restauration démontrée à partir d'une sauvegarde ;
- alertes sur les erreurs de provisionnement et les événements de sécurité ;
- procédure d'exploitation et de réponse à incident documentée.

## 5. Gouvernance et méthode de livraison

Chaque changement doit être livré par petites PR vérifiables, avec :

- problème et risque adressés ;
- preuve ou scénario reproductible ;
- changement minimal et justification ;
- tests positifs et négatifs ;
- impact opérationnel et procédure de retour arrière ;
- risques résiduels explicitement documentés.

Aucune modification destructive du VPS de production ne doit être exécutée sans sauvegarde vérifiée, fenêtre de changement, approbation du propriétaire et plan de rollback.

Les critères de sécurité ne doivent pas être déclarés atteints sur la seule base d'une CI verte. Les tests automatisés valident les scénarios couverts ; ils ne remplacent ni une revue de configuration en production ni un test d'intrusion autorisé.

## 6. Pourquoi confier la suite à notre équipe

Notre proposition se distingue par cinq engagements :

1. **Continuité :** préserver les fonctionnalités et les investissements existants.
2. **Sécurité par conception :** les opérations privilégiées sont contrôlées par des politiques déterministes, jamais par une décision libre du modèle.
3. **Preuves :** chaque affirmation de sécurité est reliée à un test, une configuration inspectée ou une observation documentée.
4. **Maîtrise du risque :** changements progressifs, sauvegardes, rollback et absence de refonte non justifiée.
5. **Responsabilité de bout en bout :** architecture, code, déploiement, observabilité et procédures d'exploitation sont traités comme un seul produit.

La reprise ne consiste pas à promettre que tout sera sécurisé immédiatement. Elle consiste à prendre la responsabilité d'un plan mesurable, à rendre les risques visibles et à les réduire dans le bon ordre.

## 7. Limites et points à confirmer avant engagement

Cette analyse est fondée sur le code consulté dans le dépôt. Les éléments suivants nécessitent un accès autorisé et une validation distincte :

- configuration réelle du VPS, SSH, sudo, UFW et Fail2ban ;
- permissions des fichiers et bases de données des sites ;
- secrets réellement présents et leur cycle de rotation ;
- configuration ISPConfig et droits du compte API ;
- routes d'authentification et d'autorisation sur l'ensemble de l'application ;
- comportement réel des webhooks et du provisionnement sous concurrence ;
- politiques Cloudflare, DNS, registrar et sauvegardes ;
- exposition réseau effective et versions réellement déployées.

Aucun test d'intrusion sur une infrastructure de production n'est inclus dans cette revue.

## 8. Décision demandée

Autoriser une première mission de reprise limitée au cadrage, à la validation des risques critiques et à leur remédiation prioritaire, sur un environnement contrôlé.

À l'issue de cette étape, le client disposera :
- d'un état des lieux étayé ;
- d'un premier ensemble de corrections livrées et testées ;
- d'une liste de risques résiduels ;
- d'une roadmap chiffrable pour l'industrialisation.

**Décision recommandée :** poursuivre Youpii avec une équipe qui assume la sécurisation et l'exploitation du produit, plutôt que multiplier les fonctionnalités sans avoir établi ces garanties.
