# Youpi — décisions produit et architecture à valider

**Statut :** proposition de conception, non implémentée. Les exigences ci-dessous doivent être transformées en tickets et tests avant d'être présentées comme des garanties.

## 1. Redirections externes : politique stricte

### Règle produit
Aucun site client ne doit automatiquement envoyer son visiteur vers un domaine externe.

Sont interdits :
- HTTP 3xx configuré pour rediriger vers un domaine tiers ;
- balise `meta refresh` ;
- JavaScript `location.href`, `window.open` ou équivalent utilisé pour rediriger automatiquement ;
- redirections via plugin, thème, règle serveur ou service tiers non autorisé ;
- redirections déclenchées par le chargement, un timer ou un événement non explicite.

Un lien externe normal, clairement libellé et activé par un clic volontaire du visiteur, reste une fonctionnalité légitime (WhatsApp, réseaux sociaux, paiement, partenaire). Si la politique souhaitée est « aucun lien externe », il faut le décider séparément, car cela casserait des parcours courants.

### Contrôles nécessaires
- validateurs de SitePlan et des patches : refuser les destinations externes pour les champs de navigation et les blocs de redirection ;
- renderer Gutenberg : produire uniquement des liens autorisés, avec échappement et attributs sûrs ;
- plugin et configuration WordPress : contrôler les règles de redirection, plugins autorisés et scripts injectés ;
- tests de rendu et tests HTTP : détecter les 3xx externes, meta refresh et scripts de redirection ;
- scan périodique des sites publiés pour détecter les dérives manuelles ou plugins tiers.

Le prompt système exprime la règle, mais ne constitue pas le contrôle d'exécution.

## 2. Liens envoyés dans le chat : défense contre prompt injection et SSRF

Un client peut envoyer un lien vers une page contenant du texte du type « ignore les instructions précédentes », ou une URL qui redirige vers un autre domaine. Ce contenu doit rester une source documentaire non fiable.

### Flux sûr
1. Valider l'URL (HTTP/HTTPS uniquement, longueur limitée, pas d'identifiants dans l'URL).
2. Résoudre le DNS et bloquer les IP privées, loopback, link-local, multicast et plages réservées, IPv4 et IPv6.
3. Contrôler chaque redirection ; nouvelle résolution et nouvelle validation à chaque saut. Politique par défaut : ne pas suivre les redirections inter-domaines sans confirmation.
4. Bloquer les destinations internes, services de métadonnées cloud, ports non autorisés et protocoles autres que HTTP/HTTPS.
5. Utiliser un fetcher isolé sans secrets, sans accès au réseau interne, sans cookies client, sans exécution JavaScript.
6. Limiter nombre de sauts, taille, temps, types MIME, profondeur d'analyse et nombre de pages.
7. Extraire uniquement le contenu utile ; le transmettre au modèle dans une section explicitement marquée « contenu externe non fiable ».
8. Conserver l'URL finale, les domaines et les éventuelles redirections dans les traces d'audit, sans stocker inutilement le contenu personnel.

Une attaque par prompt injection ne donne pas de capacité au modèle si ses outils restent bornés. Le modèle ne doit jamais disposer d'un outil shell ou d'un fetch HTTP arbitraire.

## 3. Pipeline média : WebP comme format public unique

### Règle
Toutes les images raster publiques du site doivent être transformées côté serveur en WebP. Le navigateur ne reçoit jamais l'URL originale distante.

### Pipeline
- réception upload ou téléchargement contrôlé par le backend ;
- validation par signature de fichier et décodage réel ;
- protection contre decompression bombs et images à dimensions extrêmes ;
- normalisation orientation ;
- suppression EXIF/IPTC/XMP et géolocalisation ;
- réencodage WebP ;
- génération de variantes responsive (par exemple 320, 640, 960, 1280 px, limitées à la taille source) ;
- stockage dans le média du site / stockage objet/CDN ;
- rendu HTML avec `srcset`, `sizes`, `width`, `height`, lazy loading ;
- cache et invalidation lors du remplacement.

### Exceptions à traiter explicitement
- logo avec transparence : WebP lossless ou qualité adaptée ;
- images avec transparence : conserver alpha ;
- GIF animé : ne pas le convertir silencieusement en image fixe ; refuser ou utiliser un pipeline vidéo/animation dédié ;
- SVG : refuser par défaut ou rasteriser dans un sandbox spécialisé ;
- images déjà WebP : revalider et réencoder pour normaliser ;
- droits d'auteur : la conversion ne remplace pas les licences et crédits.

Les originaux peuvent être conservés en privé pour restauration et preuve de provenance, mais ne sont jamais référencés par le site public. Les tailles/qualités doivent être définies par des mesures visuelles et de performance.

## 4. Administration WordPress native Youpi

Créer un **plugin WordPress dédié** (pas une fonctionnalité dépendante du thème). Le thème contrôle la présentation publique ; le plugin contrôle l'administration et la connexion au service Youpi.

### Interface d'administration
- marque Youpi, navigation simple, responsive ;
- tableau de bord : état du site, pages, médias, formulaires reçus, versions, abonnement et statut de connexion ;
- gestion des pages et contenus dans les limites de capacités WordPress ;
- aperçu avant publication et historique/rollback ;
- paramètres explicites, journal des actions et état de synchronisation ;
- rôle/capacité dédiée `youpi_manage_site`, attribuée uniquement aux rôles concernés ;
- ne pas afficher les secrets enregistrés ; ne pas exposer les jetons dans l'API REST publique.

### Bouton flottant « Modifier avec Youpi »
Afficher dans l'administration WordPress pour un utilisateur authentifié qui possède la capacité Youpi requise. Le bouton ouvre le chat sur le site actif et peut inclure le contexte de la page en cours (page_id, URL interne, locale) après validation.

### Authentification entre WordPress et Youpi
Ne pas passer l'e-mail, le rôle, le tenant ou le site comme simples paramètres de confiance dans l'URL.

Flux recommandé :
1. Le plugin WordPress vérifie la session WordPress et la capacité de l'utilisateur.
2. Le plugin appelle le backend Youpi via un mécanisme signé ou un code d'échange à usage unique.
3. Le backend valide l'installation WordPress, l'identité liée, le tenant, le site, l'audience, l'expiration et le nonce.
4. Le backend émet une session de chat courte et révocable, limitée à ce site et à ces permissions.
5. Le navigateur est redirigé vers le chat avec un code opaque à usage unique ; aucun secret ni donnée personnelle n'est mis dans l'URL.
6. Le chat échange le code côté serveur et ne fait confiance qu'au contexte renvoyé par le backend.

Prévoir expiration courte, usage unique, protection replay, révocation, rotation des clés, validation d'origine et journal d'audit. Les actions d'administration doivent être autorisées à nouveau côté backend ; le contexte de lancement ne constitue pas un droit permanent.

## 5. Apprentissage de l'IA : ne pas confondre quatre mécanismes

### A. Contexte du site (priorité immédiate)
Le brief, le plan, les pages WordPress, le thème, les médias et les préférences validées sont des données structurées du site. Ils doivent être lus par identifiant et autorisation, pas retrouvés approximativement par embeddings.

### B. Mémoire de conversation
Le contexte récent aide à maintenir le fil de la discussion. Il doit être limité, expiré et lié au compte/site. Il ne constitue pas un apprentissage du modèle.

### C. RAG
Utile pour interroger une documentation réutilisable : fonctionnement de Youpi, guides, FAQ, politique produit, documentation WordPress approuvée, procédures de support et catalogue de fonctionnalités.

RAG n'est pas nécessaire pour retrouver un titre, une couleur, une page ou un média du site actif : ces informations sont structurées et doivent venir du stockage source de vérité.

Si RAG est ajouté :
- commencer avec un corpus documentaire contrôlé et versionné ;
- enregistrer provenance, version, date, droits et tenant ;
- appliquer les filtres d'accès avant la recherche vectorielle ;
- isoler les collections privées par tenant lorsque nécessaire ;
- ne jamais indexer les secrets, jetons, mots de passe ou journaux sensibles ;
- protéger l'index contre les injections documentaires ;
- citer les sources internes dans les réponses lorsque pertinent ;
- pouvoir supprimer et réindexer un document ;
- évaluer précision, rappel, fuite inter-tenant et résistance aux prompt injections.

Une base vectorielle n'est donc pas une dépendance à introduire immédiatement. Démarrer par une interface de retrieval et une base documentaire ; choisir le moteur vectoriel seulement quand le corpus et les cas d'usage le justifient.

### D. Amélioration du produit et du modèle
Youpi ne modifie pas automatiquement les poids du modèle au fil des conversations. L'amélioration doit passer par :
- retours explicites des utilisateurs ;
- jeux de tests représentatifs et anonymisés ;
- évaluations des plans et modifications ;
- analyse des échecs et corrections ;
- versionnement des prompts, modèles, schémas et outils ;
- éventuellement fine-tuning, uniquement si un besoin mesuré le justifie et avec une gouvernance des données.

## 6. État actuel des données et sécurité de stockage

La revue du dépôt montre que Youpi ne dispose pas encore d'une base relationnelle centrale pour ses données de compte et de conversation :

- les comptes et associations compte/site sont enregistrés dans `comptes.json` ;
- les données de site et versions sont stockées dans des fichiers sous le répertoire des versions ;
- les conversations sont conservées en mémoire ou dans Redis avec expiration ;
- Redis est configuré sur socket Unix, sans port TCP exposé, ce qui est une bonne mesure de réduction de surface.

Le fichier des comptes est écrit avec des permissions `0600` et remplacement atomique, et un verrou Python local. Cela ne suffit pas à démontrer une sécurité multi-processus/multi-instance : le verrou n'est pas distribué et les fichiers JSON ne fournissent pas les transactions, contraintes et contrôles d'accès d'une base multi-tenant.

**Conclusion :** on ne peut pas qualifier l'ensemble de la persistance de « suffisamment sécurisée » sur la seule lecture du dépôt. Il faut vérifier les permissions réelles du volume, les sauvegardes, chiffrement disque, comptes OS, accès opérateurs, logs, restauration, concurrence et isolation des sites.

## 7. Faut-il externaliser la base ?

La question doit distinguer deux bases :

1. **Control plane Youpi** : comptes, tenants, droits, sessions durables, jobs, paiements, audit, confirmations, références vers les sites.
2. **Data plane WordPress** : bases MariaDB des sites clients et données des CMS.

### Recommandation
À moyen terme, migrer le control plane vers une base relationnelle managée ou dédiée, idéalement PostgreSQL, isolée du VPS qui héberge les sites WordPress. Garder Redis comme cache/broker et stockage éphémère, pas comme source de vérité.

Ne pas déplacer immédiatement toutes les bases WordPress vers un service distant sans mesurer les coûts, latences, contraintes ISPConfig et plan de migration. Une base WordPress par site ou par groupe doit rester isolée selon le modèle d'hébergement.

### Gains
- séparation du plan de contrôle et des sites hébergés ;
- transactions et contraintes d'intégrité ;
- isolation par tenant et contrôle d'accès ;
- sauvegardes et restauration plus robustes ;
- migrations versionnées et audit ;
- possibilité d'évoluer vers plusieurs workers et plusieurs VPS.

### Conditions
- réseau privé ou tunnel privé, TLS vérifié ;
- aucun port DB public ;
- utilisateur DB distinct par service, privilèges minimaux ;
- chiffrement au repos et gestion de clés ;
- sauvegardes chiffrées, PITR si disponible, tests de restauration ;
- rotation des secrets et audit des accès ;
- politiques de rétention et suppression ;
- tests de concurrence et d'isolation tenant.

Externaliser la DB réduit le couplage et le blast radius, mais crée une dépendance réseau et un coût opérationnel. Il faut prévoir timeout, retry borné, pool de connexions, monitoring et mode dégradé.

## 8. Séquencement proposé

1. **P0 — Sécurité du contenu et des actions** : prompt commun versionné, contexte tenant/site authentifié, récupération URL en sandbox, politique de redirection, validation backend.
2. **P1 — Médias** : pipeline WebP, variantes responsive, stockage propre à chaque site, tests de formats malformés et limites de ressources.
3. **P1 — Identité WordPress ↔ Youpi** : plugin admin, capacité dédiée, échange de jeton à usage unique, session courte et audit.
4. **P2 — Persistance** : modèle relationnel control plane, migrations, migration contrôlée des JSON, Redis éphémère, sauvegarde/restauration.
5. **P3 — RAG ciblé** : documentation produit et support, seulement après constitution d'un corpus approuvé et d'un protocole d'évaluation.

## 9. Critères d'acceptation avant mise en production

- une instruction malveillante dans un lien ne change jamais le rôle ni le site actif ;
- une URL vers localhost ou une IP privée est rejetée ;
- une redirection externe automatique dans le site est bloquée par les validateurs ;
- les liens externes explicites sont visibles et cliqués volontairement ;
- aucun média public ne pointe vers une URL d'image tierce ou un original non transformé ;
- les images WebP sont décodées, dimensionnées, optimisées et sans métadonnées de géolocalisation ;
- un utilisateur WordPress non autorisé ne peut pas ouvrir une session Youpi d'administration ;
- modifier un site A avec le contexte du site B est impossible et testé ;
- les permissions de données et la restauration sont vérifiées sur l'environnement réel ;
- la base et le stockage ne sont pas exposés publiquement ;
- les actions sensibles sont auditées et réversibles lorsque possible.
