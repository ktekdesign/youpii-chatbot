# Youpii, prototype

Youpii crée un site WordPress à partir d'une conversation. Ce prototype couvre le
cœur du système décrit dans le document de conception : l'entretien guidé, la
génération du plan du site, les corrections, le retour arrière et la publication
sur WordPress. Il n'a pas encore d'interface web : tout se teste en ligne de commande.

## Comment ça marche

1. **Entretien** (`ai.Interview`, Claude Haiku 5.5) : une question à la fois sur
   11 sujets, puis l'outil `terminer_entretien` renvoie un `Brief` structuré. Le code
   vérifie le brief (contact présent, e-mail, numéros au format international, règle
   béninoise des 10 chiffres en 01) et renvoie les erreurs au modèle, qui repose la
   question au client.
2. **Plan du site** (`ai.generate_plan`, Claude Sonnet 5.5) : l'IA choisit des
   sections dans un catalogue fermé de 12 types et remplit leurs champs. Le schéma
   `SitePlan` est donné dans les consignes (il est trop gros pour la sortie
   structurée stricte de l'API) ; Pydantic valide la réponse et les règles métier
   (slugs, couleurs, page d'accueil en premier), avec jusqu'à 2 relances en cas d'erreur.
3. **Rendu** (`render.py`) : chaque section devient des blocs Gutenberg natifs,
   avec le balisage exact de l'éditeur. L'IA n'écrit jamais de HTML. L'accroche
   devient une bannière plein écran sur photo assombrie (bloc Couverture), les
   services, l'équipe, les avis et les coordonnées sont des cartes arrondies, et les
   sections alternent fond blanc et fond teinté de la couleur principale.
4. **Publication** (`wordpress.py`) : pages créées ou mises à jour par slug, page
   d'accueil, titre et slogan du site, couleurs et police dans les styles globaux.
5. **Versions** (`versions.py`) : chaque plan est gardé, le retour arrière republie
   la version précédente.

Les sections disponibles : accroche, a_propos, services, chiffres, equipe,
temoignages, galerie, faq, appel_action, contact, don, actualites.

## Installation

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
ant auth login   # ou définir ANTHROPIC_API_KEY
```

Recommandé : `PIXABAY_API_KEY`. Créez un compte gratuit sur pixabay.com, puis ouvrez
pixabay.com/api/docs : votre clé s'affiche dans la section « Parameters ». Avec elle,
`generer` ajoute automatiquement des photos ; sans elle, le site n'a pas de photos.
Les photos sont téléchargées dans `versions/<site>/medias/`, puis envoyées dans la
médiathèque WordPress à la publication (Pixabay interdit d'utiliser ses URL directement).
Une ancienne clé `PEXELS_API_KEY` fonctionne aussi (Pexels ne délivre plus de clés).

## Essai complet

```bash
youpii entretien --sortie brief.json          # répondre aux questions de Youpii
youpii generer brief.json --site mon-site     # crée la version 1 du plan
youpii images mon-site                        # complète les photos (si clé Pixabay)
youpii apercu mon-site                        # aperçu HTML dans apercu/mon-site/
youpii modifier mon-site "Mets plutôt du vert"
youpii retour mon-site                        # annule la dernière modification

youpii theme                                  # écrit youpii-theme.zip (à installer une fois)
export WP_APP_PASSWORD="xxxx xxxx xxxx xxxx"  # mot de passe d'application WordPress
youpii publier mon-site --url https://mon-wordpress.test --utilisateur admin
```

Sans clé API, on peut tester le rendu avec l'exemple fourni :

```bash
mkdir -p versions/demo && cp exemples/plan_agence.json versions/demo/v1.json
youpii apercu demo
```

Le WordPress de test doit utiliser un thème de blocs (Twenty Twenty-Five convient)
et avoir les mots de passe d'application activés (HTTPS requis).

## Thème WordPress « Youpii »

`youpii theme` produit `youpii-theme.zip`, à installer dans WordPress
(Apparence > Thèmes > Ajouter > Téléverser un thème), puis à activer. Il apporte :

- l'en-tête (menu, bouton WhatsApp) et le pied de page, que `publier` remplit
  avec les informations du site ;
- la feuille de style Youpii (`assets/youpii.css`, la même que l'aperçu), les
  polices et les icônes ;
- le formulaire de contact : sans JavaScript, il envoie un e-mail à l'adresse de
  contact du site et garde une copie dans « Messages reçus » (anti-robots et
  limite de 5 messages par heure et par adresse) ;
- le bouton WhatsApp flottant sur toutes les pages.

`youpii publier` prévient si le thème n'est pas actif. L'aperçu local utilise
exactement le même en-tête, pied de page et style que le site publié.

Une page « don » n'est jamais créée pour une entreprise : le code la retire
si le brief n'est pas celui d'une ONG.

## Tests

```bash
pytest
```

Les tests tournent sans réseau : un faux client imite l'API Claude et un faux
serveur imite WordPress.

## Réglages

| Variable | Rôle | Défaut |
| --- | --- | --- |
| `YOUPII_INTERVIEW_MODEL` | Modèle de l'entretien | `claude-haiku-5-5` |
| `YOUPII_BUILD_MODEL` | Modèle de génération et corrections | `claude-sonnet-5-5` |
| `YOUPII_VERSIONS_DIR` | Dossier des versions | `versions` |
| `YOUPII_LOG=INFO` | Affiche la consommation de jetons de chaque appel | `WARNING` |

Sur Sonnet 5.5, le repli serveur (`fallbacks: "default"`) est activé : si une
demande est refusée par les filtres de sécurité, l'API la relance sur un autre
modèle dans le même appel. Il suffit de retirer `fallbacks` et `betas` dans
`ai.py` pour le désactiver.

## Limites connues et prochaines étapes

- Pas encore testé contre l'API Claude réelle ni contre un vrai WordPress.
- Une correction renvoie le plan complet. Pour réduire le coût, passer à des
  corrections ciblées sur une section.
- Le menu du site s'appuie sur la navigation par défaut du thème.
- La page Boutique présente les offres avec commande par WhatsApp ; le paiement en ligne (WooCommerce) viendra plus tard.
- À venir : interface de chat web, création automatique d'un WordPress par client
  (WP-CLI), quotas, paiement Mobile Money.
