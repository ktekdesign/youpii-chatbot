# Gutenberg adapter v1 — import et prévisualisation

## Portée

Cette première tranche ajoute un adaptateur WordPress authentifié pour importer la structure
renvoyée par `parse_blocks()` et prévisualiser sa sérialisation avec `serialize_blocks()`.

Elle ne publie et ne modifie aucun contenu. L'écriture WordPress reste désactivée tant que
la stratégie de concurrence, la validation des blocs modifiables et les tests sur staging
ne sont pas terminés.

## Routes REST

Le fichier `wordpress-plugin/youpii-admin/includes/class-youpii-gutenberg-adapter.php`
déclare la classe `Youpii_Gutenberg_Adapter`. Le bootstrap du plugin doit charger ce fichier
et enregistrer ses routes lors de `rest_api_init` :

```php
require_once YOUPII_ADMIN_DIR . 'includes/class-youpii-gutenberg-adapter.php';
add_action('rest_api_init', ['Youpii_Gutenberg_Adapter', 'register_routes']);
```

- `GET /wp-json/youpii/v1/documents/{id}`: retourne les métadonnées, la référence de
  concurrence WordPress, le SHA-256 du contenu et l'arbre `parse_blocks()`.
- `POST /wp-json/youpii/v1/documents/{id}/serialize-preview`: reçoit un tableau de blocs,
  exécute `serialize_blocks()` et retourne le contenu sérialisé et son empreinte.
  La réponse contient explicitement `persisted: false`.

Les deux routes exigent la permission WordPress `edit_post` sur le document et limitent
les types aux pages et articles. Avec l'authentification REST par cookie WordPress,
les requêtes d'écriture REST doivent aussi fournir le nonce REST `wp_rest`.

## Préservation et limites

- Le parsing et la sérialisation sont effectués par WordPress, pas par une réimplémentation
  Python du langage de commentaires Gutenberg.
- Les blocs sont conservés comme données opaques ; les clés inconnues ne sont pas supprimées.
- Les limites de nombre de blocs, profondeur et taille sont contrôlées avant sérialisation.
- La validation structurelle n'est pas une sanitisation HTML.
- L'aperçu n'exécute pas de code et ne persiste rien.
- Le contrat JSON de la Phase 1 utilise le champ `raw` pour un bloc opaque. Le mapping
  `blocks` REST vers les nœuds `gutenberg` du Document Model doit être réalisé dans le
  client Python avant intégration au canvas.

## Intégration encore nécessaire

Le plugin WordPress est développé dans une PR distincte. Ce fichier doit être chargé par son
bootstrap après intégration de cette PR dans la branche contenant le plugin. Il ne doit pas
être considéré comme actif tant que ce câblage n'est pas présent.

## Critères avant toute écriture

1. Tests WordPress réels sur les blocs natifs, imbriqués, dynamiques et tiers.
2. Test d'aller-retour parse/serialize sur des pages représentatives.
3. Conflit si `content_sha256` ou `modified_gmt` diffère de la référence importée.
4. Revalidation de `edit_post` au moment de l'écriture.
5. Révisions WordPress conservées et vérifiées après sauvegarde.
6. Aucun écrasement automatique des blocs opaques modifiés entre import et sauvegarde.

Aucun résultat de test PHP ou staging n'est revendiqué dans cette tranche.
