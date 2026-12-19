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

## Installation et mises à jour

Le provisioning Youpii installe et active automatiquement ce plugin sur chaque site WordPress créé ou reprovisionné :

1. Le backend construit un ZIP déterministe à partir de `wordpress-plugin/youpii-admin/` et calcule son empreinte SHA-256.
2. L'archive est transférée temporairement dans `/tmp` sur le VPS, puis attribuée à l'utilisateur du site.
3. WP-CLI installe ou remplace le plugin avec `--force --activate`, sous l'identité Unix du site.
4. Le provisioning vérifie ensuite que `youpii-admin` est actif et supprime l'archive temporaire.

La même opération est rejouée à chaque exécution de `youpii mettre-en-ligne <site>` : elle met donc à jour le plugin des sites existants sans intervention manuelle. En cas d'échec de l'installation ou de l'activation, le provisioning échoue au lieu de déclarer le site prêt.

La capacité `manage_youpii_site` est attribuée aux rôles WordPress `administrator` et `editor` par le hook d'activation du plugin. Ouvrir ensuite « Mon site » dans l'administration.

L'actualisation du plugin ne met pas à jour le cœur WordPress, les thèmes ou les autres extensions.

## Limites connues — intégration en cours

Le bouton ouvre actuellement une page d'intégration dédiée dans WordPress. Il **ne crée pas de session chatbot**. Le backend Youpii actuel ne fournit pas encore de protocole d'échange de code à usage unique. Aucun identifiant de site, rôle ou compte n'est donc passé en query string et aucune session n'est simulée.

Le handoff SSO est maintenant implémenté dans la branche `feature/wordpress-sso-handoff` :

1. Le provisioning génère un secret SSO dédié par site (distinct de la clé de purge) et le stocke dans l'option WordPress non autoloadée.
2. Le plugin vérifie la capacité WordPress, demande un consentement explicite et signe une requête serveur-à-serveur HMAC avec timestamp et nonce.
3. Le backend vérifie la signature, l'association site/compte, l'état WordPress et l'éligibilité de la formule.
4. Le backend crée un code opaque aléatoire, stocké dans Redis avec TTL de 60 secondes. Le nonce est protégé contre le rejeu.
5. Le navigateur transporte le code dans le fragment URL (non transmis dans les requêtes HTTP), puis l'échange contre une session Youpii. Redis `GETDEL` garantit un échange unique.
6. Le backend revérifie l'association et l'éligibilité avant d'ouvrir le site dans la conversation.

Le SSO échoue volontairement si Redis n'est pas configuré ou disponible, si l'URL publique HTTPS du chat n'est pas configurée, si le site n'est pas associé à un compte vérifié, ou si la formule ne permet pas l'édition par chat.

Pour les sites déjà provisionnés avant ce changement, le champ `admin_secret` et les options WordPress ne sont pas ajoutés rétroactivement : une procédure de rotation/provisionnement doit être exécutée avant activation du SSO. Le plugin doit être installé et activé sur le site WordPress.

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
