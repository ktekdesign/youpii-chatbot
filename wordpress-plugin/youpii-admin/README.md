# Plugin Youpii — Administration du site

Plugin WordPress indépendant du thème pour fournir une interface simplifiée aux clients Youpii.

## Fonctionnalités livrées

- Tableau de bord avec indicateurs de contenu et raccourcis.
- Liste des pages, état, dernière modification, liens vers l'éditeur WordPress.
- Accès à la médiathèque et ajout de médias via les écrans WordPress natifs.
- Historique des révisions WordPress et restauration protégée par nonce + capacités.
- Réglages essentiels : nom, description et page d'accueil.
- Entrée « Modifier avec Youpii » dans la barre d'administration du site, uniquement pour un utilisateur connecté avec la capacité dédiée.
- Navigation d'administration simplifiée pour les rôles client non administrateurs.

## Installation

1. Compresser le dossier `youpii-admin` en ZIP ou le copier dans `wp-content/plugins/`.
2. Activer « Youpii — Administration du site » dans Extensions.
3. La capacité `manage_youpii_site` est attribuée aux rôles WordPress `administrator` et `editor` à l'activation.
4. Ouvrir « Mon site » dans l'administration.

## Limites connues — intégration en cours

Le bouton ouvre actuellement une page d'intégration dédiée dans WordPress. Il **ne crée pas de session chatbot**. Le backend Youpii actuel ne fournit pas encore de protocole d'échange de code à usage unique. Aucun identifiant de site, rôle ou compte n'est donc passé en query string et aucune session n'est simulée.

La prochaine étape backend doit implémenter un handoff serveur-à-serveur : vérification de l'installation WordPress, code aléatoire à usage unique avec expiration courte, audience et nonce, échange côté serveur, révocation et autorisation de chaque action par site/tenant.

## Sécurité

- Chaque écran vérifie une capacité WordPress.
- Les formulaires d'écriture vérifient un nonce, puis revalident la capacité.
- Les sorties HTML sont échappées.
- Les URL d'action sont générées par WordPress.
- La restauration est limitée aux révisions d'une page que l'utilisateur peut éditer.
- Le masquage des menus natifs est uniquement une simplification UX ; les capacités WordPress restent la frontière de sécurité.
- Les utilisateurs disposant de `manage_options` conservent l'administration WordPress native pour éviter de masquer les outils techniques aux administrateurs.

## Validation manuelle requise

Tester sur une instance WordPress de staging avec les versions PHP/WordPress réellement utilisées :

- Activation/désactivation du plugin.
- Rôles administrateur, éditeur et abonné.
- Nonce invalide et accès direct sans capacité.
- Pages publiées, brouillons, privées et futures.
- Téléversement d'images et fichiers non-images.
- Restauration de révisions et absence de révisions.
- Configuration du site avec et sans page d'accueil statique.
- Compatibilité avec les plugins de sécurité, multisite et thèmes installés.

Cette version n'a pas été exécutée sur le VPS de production et ne constitue pas une validation de sécurité ou de compatibilité en production.
