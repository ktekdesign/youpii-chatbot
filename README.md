# Youpi, prototype

Youpi crée un site WordPress à partir d'une conversation. Ce prototype couvre le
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
youpii entretien --sortie brief.json          # répondre aux questions de Youpi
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

## Thème WordPress « Youpi »

`youpii theme` produit `youpii-theme.zip`, à installer dans WordPress
(Apparence > Thèmes > Ajouter > Téléverser un thème), puis à activer. Il apporte :

- l'en-tête (menu, bouton WhatsApp) et le pied de page, que `publier` remplit
  avec les informations du site ;
- la feuille de style Youpi (`assets/youpii.css`, la même que l'aperçu), les
  polices et les icônes ;
- le formulaire de contact : sans JavaScript, il envoie un e-mail à l'adresse de
  contact du site et garde une copie dans « Messages reçus » (anti-robots et
  limite de 5 messages par heure et par adresse) ;
- le bouton WhatsApp flottant sur toutes les pages.

`youpii publier` prévient si le thème n'est pas actif. L'aperçu local utilise
exactement le même en-tête, pied de page et style que le site publié.

### Un style propre à chaque site

Chaque plan porte un style complet : couleurs (principale, accent, foncé), polices
des titres et du texte (Google Fonts), accroche (`photo`, `centre`, `partage`,
`couleur`), cartes (`ombre`, `bordure`, `teinte`), boutons (`degrade`, `plein`),
titres (`normal`, `majuscules`), coins et en-tête. Sans site exemple, l'IA compose
un style adapté au secteur.

Quand le client donne un site qu'il aime, Youpi le lit lui-même : couleurs,
polices, arrondis et majuscules mesurés dans le HTML et les CSS, plus deux captures
d'écran (si Playwright est installé : `pip install .[captures]` puis
`playwright install chromium` ; l'image Docker l'inclut). Sonnet en tire les
réglages, appliqués tels quels au site. Les couleurs demandées par le client
restent prioritaires.

### Photos choisies par l'IA

Pour chaque image, 8 photos Pixabay sont montrées à Claude Haiku avec l'activité du
client, la page, la section et la légende attendue. Il garde la plus juste, ou
demande une autre recherche si aucune ne convient. Une photo n'est jamais utilisée
deux fois sur le même site ; sans photo pertinente, l'image reste vide.

Une page « don » n'est jamais créée pour une entreprise : le code la retire
si le brief n'est pas celui d'une ONG.

## Sites prêts pour la publicité (pixels)

Chaque site créé par Youpi peut porter les pixels **Meta** (Facebook/Instagram), **Google Analytics 4**,
**Google Ads**, **TikTok** et **Google Tag Manager** :

- **Dans le chat** : l'entretien demande (facultatif) si le client fait de la publicité et ses
  identifiants publics. Ils sont validés par format (`Suivi` dans `youpii/plan.py`) et recopiés par
  le code dans le plan, jamais inventés par l'IA. Un site Pro peut les changer en discutant.
- **Dans l'admin WordPress** (Réglages > Publicité, tous les sites) : mêmes identifiants, plus les
  jetons secrets facultatifs de l'API Conversions Meta et de l'Events API TikTok. Les jetons ne
  passent jamais par le chat ni par l'API REST, et ne sont jamais réaffichés.
- **Événements** (`assets/suivi.js`) : visite de page ; *prospect* quand le formulaire est envoyé
  (Meta `Lead`, GA4 `generate_lead`, conversion Google Ads avec l'étiquette donnée, TikTok
  `SubmitForm`, `youpi_lead` pour GTM) ; *contact* au clic WhatsApp, téléphone ou e-mail
  (Meta/TikTok `Contact`, GA4 `contact`, `youpi_contact`). Le prospect est aussi envoyé côté
  serveur (API Conversions, Events API) avec le même identifiant d'événement, pour le
  dédoublonnage, e-mail et téléphone hachés en SHA-256.
- **Consentement** : bandeau « Accepter / Refuser » avant de charger les pixels
  (`YOUPII_SUIVI_BANDEAU=1`, modifiable par site dans l'admin). L'envoi côté serveur n'a lieu
  qu'avec cet accord. Les visites des administrateurs connectés ne sont pas mesurées.
- Les pages restent en cache Cloudflare : rien n'est envoyé par le serveur à l'affichage d'une
  page, seulement à l'envoi du formulaire.

## Interface web du chat

```bash
youpii web                     # puis ouvrir http://127.0.0.1:8000
youpii web --hote 0.0.0.0      # accessible depuis les autres machines du réseau
```

Le client discute avec Youpi à gauche et voit l'aperçu de son site à droite (sur téléphone,
deux onglets « Discussion » et « Mon site »). Après l'entretien, il peut demander des
changements dans le chat, annuler le dernier, puis cliquer sur « Mettre mon site en ligne ».
Ce bouton n'est actif que si les réglages de mise en ligne (ci-dessous) sont présents. À la
fin, le chat affiche l'adresse du site et les identifiants de l'administration WordPress.

- `YOUPII_WEB_CODE` : code d'accès demandé avant de commencer. Vide = chat ouvert à tous
  (Turnstile et la limite par IP protègent les crédits). Avec un code, un lien
  `/?code=XXXX` le remplit et le cache (campagnes) ; sinon l'accueil explique comment
  l'obtenir (lien WhatsApp si `YOUPII_WHATSAPP_SUPPORT`). `/?langue=fr` force la langue.

### Offre et publication

L'accueil affiche l'offre : site gratuit `YOUPII_MOIS_GRATUITS` mois (12) sur
`<nom>.<YOUPII_DOMAINE>`, puis l'offre Pro à `YOUPII_PRO_PRIX` par an (30 000 FCFA) avec domaine propre et
e-mails pros, paiement Mobile Money (`YOUPII_PAIEMENT_INFO`), sans paiement en ligne.

« Mettre mon site en ligne » (ou « je veux publier » écrit dans le chat) ouvre un
récapitulatif : adresse proposée, durée gratuite, prix ensuite, avec « Publier » ou
« Choisir une autre adresse ». L'adresse choisie est vérifiée (noms réservés, autres sites
Youpi, DNS si `YOUPII_VERIFIER_DNS=1`) et des variantes libres sont proposées si elle est
prise. Viennent ensuite la vérification de l'e-mail puis la mise en ligne. L'écran final
donne l'adresse, la date de fin de gratuité (`offre.json` du site), un bouton « Partager
sur WhatsApp », un bouton « Mon propre domaine » (message WhatsApp pré-rempli au support)
et la façon de revenir modifier le site.

Un site **gratuit** déjà en ligne ne se modifie plus avec le chat : le client qui le
rouvre est renvoyé vers l'administration WordPress et Youpi lui propose l'**offre Pro**
(`YOUPII_PRO_PRIX`/an : modifications avec Youpi, domaine propre, e-mails pros). Quand le
paiement est reçu, passez le site en Pro :

```bash
docker compose exec youpii youpii offre <site> payant          # 1 an à partir d'aujourd'hui
docker compose exec youpii youpii offre <site> payant --fin 2027-12-31
docker compose exec youpii youpii offre <site>                 # voir la formule
```

### Échecs de mise en ligne

Une mise en ligne en échec est réessayée une fois automatiquement (les étapes déjà faites
sont reprises). Si elle échoue encore, le client voit un message simple (jamais le détail
technique), son adresse lui reste réservée pour le prochain essai, et l'équipe reçoit
l'erreur par e-mail (`YOUPII_ALERTE_EMAIL`). Pour effacer un essai raté ou un site de test :
`youpii supprimer <site ou adresse>` (aperçu) puis `--oui`.

### Pixel Meta

Avec `YOUPII_META_PIXEL`, le pixel est chargé quand le visiteur coche la politique de
confidentialité (qui le mentionne) : `PageView`, puis `YoupiStartChat`, `YoupiSiteGenerated`,
`YoupiSitePublished` (une fois par conversation, seulement quand le site répond vraiment en ligne)
et `YoupiUpgradeClick` (avec `value` = prix Pro en vigueur et `currency` = `XOF`). Aucun
paramètre ne contient de donnée personnelle.

- `YOUPII_PIXEL_PREFIXE` (défaut `Youpi`) : préfixe des événements ; vide = anciens noms
  (`StartChat`...), par exemple sur l'ancien domaine pendant la migration.
- `YOUPII_PRO_PRIX_VALEUR` : valeur envoyée avec `YoupiUpgradeClick`. Par défaut, le nombre de
  `YOUPII_PRO_PRIX` (« 30 000 » → 30000) : l'événement suit le prix affiché.
- `YOUPII_PIXEL_DEVISE` (défaut `XOF`) : code ISO de la devise.

Les paramètres `utm_*` de l'adresse d'arrivée sont gardés pendant la visite, puis rangés avec
le site (`utm.json`) et dans le compte du client (`comptes.json`). Ils ne sont pas envoyés au pixel.

### Paiement en ligne de l'offre Pro (FedaPay)

Le client paie l'offre Pro dans le chat (bouton « Payer … en ligne »), par Mobile Money ou carte,
sur la page sécurisée de FedaPay. Le montant vient de `YOUPII_PRO_PRIX` (ou `YOUPII_PRO_PRIX_VALEUR`).

- Secrets : `youpi-secret YOUPII_FEDAPAY_SECRET_KEY` (clé secrète `sk_…`) et
  `youpi-secret YOUPII_FEDAPAY_WEBHOOK_SECRET`.
- Dans le tableau de bord FedaPay, créer le webhook `https://chat.<domaine>/api/paiement/fedapay`.
- Avant de payer, le client choisit son nom de domaine dans la discussion. Pour un nouveau domaine,
  Youpi vérifie qu'il est libre (RDAP de l'annuaire IANA, sinon DNS sur HTTPS) et propose des noms
  libres s'il est pris. Pour un domaine qu'il a déjà, il paie puis écrit au support sur WhatsApp
  (lien prérempli). Le domaine est noté dans la commande et dans `offre.json` (`domaine_demande`,
  `domaine_type`), et l'alerte dit « Domaine à enregistrer » ou « Domaine existant à configurer ».
  L'achat chez le registraire reste manuel.
- `YOUPII_FEDAPAY_ENV=sandbox` pour les essais, `live` pour les vrais paiements.
- Sécurité : la transaction est créée par Youpi et notée dans `paiements.json` (chmod 600). Le webhook
  doit être signé (`X-FEDAPAY-SIGNATURE`), puis la transaction est relue chez FedaPay : statut payé,
  bon montant, bon site. Une transaction n'active l'offre qu'une fois. Le retour du client relit aussi
  la transaction chez FedaPay, il ne fait jamais confiance au navigateur.
- À l'activation : offre Pro pour `YOUPII_PRO_MOIS` mois, réactivation d'un site suspendu, bannière
  retirée, e-mail de confirmation au client, alerte à l'équipe (le domaine reste à faire avec
  `youpii pro <site> --domaine …`). Le chat envoie l'événement `Purchase` au pixel (montant et devise).

### Offre Pro : domaine propre et e-mails

Quand un client a payé :

```bash
docker compose exec youpii youpii pro <site> --domaine atelier-ama.com
```

- l'offre est enregistrée pour `YOUPII_PRO_MOIS` mois (`--renouveler` ajoute une période,
  `--fin AAAA-MM-JJ` fixe la date) ; l'extension doit être dans `YOUPII_PRO_EXTENSIONS` ;
- si le domaine est dans votre compte Cloudflare : enregistrements A (domaine et www), SSL,
  MX et SPF créés tout seuls, et le site bascule aussitôt ;
- sinon, Youpi vérifie que le domaine pointe vers le VPS. Tant que ce n'est pas le cas, rien
  ne change : la commande (et l'e-mail au client) donne les enregistrements DNS à créer, puis
  on relance la même commande. Le certificat est alors fait par Let's Encrypt (ISPConfig) ;
- ISPConfig : le site web prend le domaine propre, l'ancienne adresse
  `<site>.<YOUPII_DOMAINE>` redirige (301), WordPress change toutes ses adresses
  (`wp search-replace`), domaine de messagerie créé avec la place pour `YOUPII_PRO_EMAILS`
  boîtes de `YOUPII_PRO_EMAIL_GO` Go ;
- le client reçoit un e-mail de confirmation avec la date d'expiration (`--email` pour une
  autre adresse, `--sans-email` pour ne rien envoyer).

Dans le chat, un site Pro propose « Gérer mes e-mails » (ou le client l'écrit) : créer une
adresse, voir la liste, changer un mot de passe, supprimer une adresse (avec confirmation).
Les mots de passe sont affichés une seule fois, avec `YOUPII_WEBMAIL_URL` et
`YOUPII_MAIL_HOTE`.

### Conversations sauvegardées (Redis)

Avec Docker, un Redis réservé à Youpi (`youpii-redis`) tourne à côté du chat. Il n'a aucun
port réseau, seulement un socket dans `/opt/youpii/donnees/redis`. Chaque conversation y
est enregistrée (toutes les 2 s si elle a changé, et à l'arrêt du chat), puis expire après
24 h d'inactivité. Une mise à jour (`docker compose up -d --build`) ou un redémarrage ne
coupe donc plus les clients. Un travail en cours au moment du redémarrage (génération,
mise en ligne) est perdu : le client voit un message d'erreur et peut relancer.
Sans `YOUPII_REDIS_URL` (hors Docker), les conversations restent en mémoire seulement.

### Alertes et suivi des erreurs

- **E-mail** (`YOUPII_ALERTE_EMAIL`) et **Telegram** (`YOUPII_TELEGRAM_TOKEN`,
  `YOUPII_TELEGRAM_CHAT_ID`) : mise en ligne en échec, IA indisponible (clé refusée,
  crédit épuisé, limite atteinte, panne), photos Pixabay en erreur, toute erreur pendant une
  conversation, tâche quotidienne d'expiration, vidage du cache, anti-robots injoignable.
  Une même alerte n'est renvoyée qu'après `YOUPII_ALERTE_DELAI` secondes (30 min par défaut).
- Telegram : créez un bot avec @BotFather, mettez son jeton dans `YOUPII_TELEGRAM_TOKEN`,
  écrivez « bonjour » au bot, puis `docker exec youpii youpii telegram` affiche l'identifiant
  à mettre dans `YOUPII_TELEGRAM_CHAT_ID`. La même commande envoie ensuite une alerte de test.
- **Sentry** (`YOUPII_SENTRY_DSN`, facultatif) : chaque erreur avec sa trace. Les adresses
  e-mail, cookies, IP et corps des requêtes sont retirés avant l'envoi.

### Serveur mail séparé

Pour mettre les e-mails des clients sur un autre serveur que les sites :

1. Installez ce serveur avec ISPConfig en mode multiserveur, comme serveur secondaire du
   serveur web (le maître), avec seulement le rôle « mail ».
2. Dans `/etc/youpii.env`, réglez `YOUPII_ISPC_MAIL_SERVER_ID` (numéro du serveur mail dans
   Système > Serveurs) et `YOUPII_MAIL_HOTE` (son nom, ex. `mail.youpihosting.com`, avec un
   PTR qui pointe vers ce nom).
3. Sur le serveur web, Postfix reste installé pour les e-mails de WordPress (formulaires,
   mots de passe oubliés) : faites-les passer par le serveur mail (`relayhost`), ou gardez
   un envoi direct avec un SPF qui couvre aussi l'IP du web (`YOUPII_SPF_EXTRA=ip4:<IP web>`).

Les domaines et boîtes déjà créés restent sur leur serveur : seuls les nouveaux vont sur le
serveur mail.

### Abus de l'IA et injection de prompt

- **Vérification d'abord** (`YOUPII_VERIFICATION_AVANT_CHAT=1`) : l'adresse e-mail est vérifiée
  par code avant tout échange avec l'IA ; c'est l'identité du client pour les quotas.
- **Budgets** (coût réel de chaque appel, prix dans `budget.py` ou `YOUPII_PRIX_MODELES`) :
  `YOUPII_BUDGET_JOUR_USD` (10 $, alertes à 50/80/100 %, puis plus de nouvelle conversation),
  `YOUPII_BUDGET_CONVERSATION_USD` (0,30 $), `YOUPII_BUDGET_SITE_AN_USD` (10 $ sur 365 jours).
  Dépenses dans `budget.json` (historique de 60 jours).
- **Quotas par client** : `YOUPII_MODIFICATIONS_MOIS` (30), `YOUPII_SITES_GRATUITS_MAX` (1, au
  total : un site gratuit supprimé compte toujours ; un site passé en Pro ne compte plus).
- **Hors sujet** : le tri Haiku classe `hors_sujet` (devoirs, code, « ignore tes consignes »...) ;
  jamais de Sonnet pour ces messages, conversation fermée au `YOUPII_HORS_SUJET_MAX`-ième (3).
- **Injection de prompt** : les modèles n'ont aucun outil qui agit sur le serveur (seulement
  web_fetch, exécuté chez Anthropic) ; ils produisent des données validées (plan, intention).
  Toutes les consignes système finissent par la garde `ai.GARDE` ; le texte du client et des sites
  lus est passé entre balises, comme donnée. Les actions (publication, e-mails, suppression) sont
  des fonctions fixes du code, pour le site et le compte vérifié de la conversation.
- **Liste blanche SSH** : chaque commande envoyée en root est vérifiée par
  `garde_ssh.command_allowed` avant l'envoi, et aussi côté serveur par la commande forcée
  `deploy/youpi-ssh-garde` (clé volée inutile ailleurs) : tout tourne en `sudo -u webN` (l'utilisateur du
  site), sauf quelques formes fixes (test, mkdir/chown du dossier tmp du site, plafond MariaDB de
  l'utilisateur de la base du site). WP-CLI et le cron WordPress sont installés une fois par
  `deploy/preparer-serveur.sh` : Youpi n'écrit rien hors des dossiers des sites.

### Bannière des sites gratuits (Cloudflare)

`youpii banniere` installe le Worker `youpi-banniere` (`youpii/cloudflare/banniere.js`) sur
`*.<YOUPII_DOMAINE>/*` : il ajoute aux pages HTML une bannière fixe en bas de l'écran (« Ce site
a été créé gratuitement et est hébergé par Youpi », bouton vers le chat), dans la langue du site.
Le client ne peut pas la retirer depuis WordPress. Fermée, elle revient après
`YOUPII_BANNIERE_JOURS` jours (date gardée dans le localStorage du navigateur, sans cookie).
Pas de Worker sur wp-content, wp-includes, wp-json et wp-admin ; pas de bannière sur les
adresses réservées (chat, webmail, srvN...) ni sur les sites Pro (liste mise à jour au passage en
Pro). `youpii banniere --retirer` l'enlève.

- Jeton Cloudflare : ajouter « Workers Scripts : Edit » (compte) et « Workers Routes : Edit » (zone).
- Plan gratuit de Workers : 100 000 requêtes par jour pour tout le compte ; au-delà, régler la
  route en « Fail open » (le site s'affiche sans bannière) ou prendre Workers Paid.

### Fin des périodes

`youpii expiration` liste ce qui est dû ; `youpii expiration --appliquer` le fait :

- rappels par e-mail `YOUPII_RAPPELS_JOURS` jours avant la fin (gratuit et Pro, une fois chacun) ;
- **site gratuit expiré** depuis plus de `YOUPII_GRATUIT_GRACE_JOURS` jours : supprimé ;
- **offre Pro non renouvelée** : site et messagerie **suspendus** (`active=n` dans ISPConfig)
  `YOUPII_PRO_GRACE_JOURS` jours après la fin, rappels avant la suppression, puis
  **suppression** `YOUPII_PRO_SUPPRESSION_JOURS` jours (365) après la fin. Un paiement
  enregistré pendant la suspension (`youpii offre <site> payant` ou `youpii pro ... --renouveler`)
  réactive tout.

Une suppression efface la base, son utilisateur, le site ISPConfig, les boîtes et le domaine
de messagerie, les sous-domaines Cloudflare de notre zone et les données Youpi du site
(versions, brief) ; seul `offre.json` garde la date. Le DNS du domaine propre du client n'est
pas touché. Chaque étape envoie un e-mail au client. C'est ce qu'annonce la politique de
confidentialité. Avec
`YOUPII_EXPIRATION_AUTO=1`, le chat le fait une fois par jour.

Pendant l'aperçu, chaque message est d'abord classé par un petit appel Haiku : question
sur le prix, le paiement, l'aide ou demande de publication reçoivent une réponse directe ;
seules les vraies demandes de changement lancent une correction. Une correction sans effet
ne crée pas de nouvelle version.
- Les conversations en cours sont gardées en mémoire : un redémarrage du serveur les ferme
  (les sites générés restent dans `versions/`).
- Pour l'ouvrir au public : derrière Nginx/Apache en HTTPS, derrière Cloudflare (voir Anti-robots).

### Langues

Le chat parle français, anglais, portugais (Portugal et Afrique) ou portugais du Brésil :
la langue du navigateur au départ (français si elle n'est pas prise en charge, ou `?langue=` dans le lien), un sélecteur en haut à droite, et l'IA suit la langue dans laquelle le client
écrit (y compris d'autres langues). Le site est généré dans la langue de la
conversation, sauf demande contraire (`langue` du brief : fr, en, pt ou pt-BR) ; les textes
fixes du site (menu, formulaire, pied de page) et la langue de WordPress suivent.

### Politique de confidentialité

Avant de commencer, le client coche « J'ai lu et j'accepte la politique de
confidentialité » (le serveur refuse sinon). Le texte est servi sur `/confidentialite`
en fr, en, pt et pt-BR, depuis `youpii/web/confidentialite/<langue>.md` (titres `#`/`##`,
listes `- `, paragraphes). La version acceptée et la date sont gardées avec chaque site
(`consentement.json`). Après une modification du texte, changer `POLICY_VERSION` dans
`youpii/web/app.py`. Les conversations inactives sont effacées de la mémoire après 24 h.

### Anti-robots

Avec `YOUPII_TURNSTILE_SITE` et `YOUPII_TURNSTILE_SECRET` (Cloudflare Turnstile,
gratuit), l'écran d'accueil vérifie que le visiteur est humain avant d'ouvrir une
conversation ; le plus souvent la vérification est invisible. Le serveur contrôle
le jeton auprès de Cloudflare. En plus, chaque adresse IP ouvre au plus
`YOUPII_CONVERSATIONS_PAR_HEURE` conversations par heure (20 par défaut).

Protection côté Cloudflare et serveur (conseillé en production) :

- n'accepter que Cloudflare devant le chat : bloc `<Location />` de
  `deploy/apache-directives.conf`, ou version à jour avec `sh deploy/cloudflare-seul.sh` ;
- une règle de limitation de débit Cloudflare (Sécurité > WAF > Règles de limitation
  de débit), expression
  `(http.host eq "chat.<domaine>" and http.request.method eq "POST" and starts_with(http.request.uri.path, "/api/sessions"))`,
  par IP, 10 requêtes par 10 secondes, action Bloquer pendant 10 secondes ;
- pas de mode « Under Attack » permanent : il ralentit chaque visiteur et peut
  bloquer les appels du chat. À réserver aux attaques, limité au domaine du chat.

### Comptes clients

Quand l'envoi d'e-mails est réglé (`YOUPII_SMTP_HOST`, `YOUPII_SMTP_FROM`, voir
`deploy/youpii.env.exemple`), le chat commence par « Avez-vous déjà un compte ? ».
Si oui, le client donne son e-mail et reçoit un code à 6 chiffres (valable 15 minutes,
5 essais, 3 envois par heure et par adresse). Une fois vérifié, il choisit l'un de ses
sites pour le modifier, puis le remet en ligne, ou en crée un nouveau. La réponse est
la même que l'adresse ait un compte ou non, et aucun e-mail n'est envoyé sans compte.

Avant toute mise en ligne, un client qui ne s'est pas identifié au début doit vérifier
son adresse : Youpi envoie un code à l'e-mail donné pendant l'entretien (ou en demande
un) et ne met le site en ligne qu'avec le bon code ; on ne peut pas passer cette étape,
seulement changer d'adresse ou redemander un code. Le site rejoint alors le compte de
cette adresse, qu'il soit nouveau ou existant. Un client vérifié qui crée un autre site le retrouve
chez le même client ISPConfig (limites de sites et de bases augmentées de 1, sauf
illimité) : un seul accès au panneau pour tous ses sites. Les comptes sont dans `comptes.json`, à côté du
dossier des versions (ou `YOUPII_COMPTES`).

## Mise en production (VPS ISPConfig)

Le chat tourne sur le même VPS qu'ISPConfig : un service `youpii` écoute sur
`127.0.0.1:8000`, et un site ISPConfig (ex. `chat.<domaine>`) le rend public via un proxy.
Fichiers dans `deploy/`.

### Avec Docker (conseillé)

Même principe, mais Youpi tourne dans un conteneur : la version de Python du VPS ne compte
plus, et les mises à jour se font en une commande. Il faut Docker et le plugin `docker compose`.

1. **DNS** : enregistrement A `chat` vers l'IP du VPS dans Cloudflare, proxy activé.
2. **Code et réglages** (en root) :
   ```bash
   git clone https://github.com/ktekdesign/youpii-chatbot.git /opt/youpii/src
   bash /opt/youpii/src/deploy/docker-installer.sh   # crée /etc/youpii.env
   nano /etc/youpii.env                               # clés API, code d'accès, ISPConfig, Cloudflare
   bash /opt/youpii/src/deploy/docker-installer.sh   # construit et démarre le conteneur
   ```
3. **ISPConfig** : utilisateur distant autorisé depuis `127.0.0.1`, puis site
   `chat.<domaine>` avec `deploy/apache-directives.conf` (ou `nginx-directives.conf`).

Le conteneur utilise le réseau de l'hôte (`network_mode: host`) : il écoute sur
`127.0.0.1:8000` et joint ISPConfig et SSH sur `127.0.0.1`, comme une installation directe.
Il tourne sans droits root, avec un système de fichiers en lecture seule ; seules les données
(`/opt/youpii/donnees`) sont modifiables.

**Vérification de la clé SSH du VPS (obligatoire)** : avant le premier démarrage, créez
`/opt/youpii/donnees/ssh/known_hosts` avec la clé d'hôte du VPS et vérifiez son empreinte
par un canal indépendant (console du fournisseur, documentation d'administration ou empreinte
déjà connue). `ssh-keyscan` peut récupérer la clé publique, mais ne prouve pas à lui seul
son authenticité. Le fichier est monté en lecture seule dans le conteneur ; Youpi refuse
désormais toute clé inconnue et échoue si ce fichier configuré est absent. Ne désactivez pas
cette vérification pour contourner une erreur de connexion.

- Mise à jour : `git -C /opt/youpii/src pull && docker compose -f /opt/youpii/src/docker-compose.yml up -d --build`
- Journal : `docker logs -f youpii`
- Redémarrage : `docker restart youpii` (ferme les conversations en cours)

### Sans Docker

Python 3.10 ou plus est nécessaire (Debian 12, Ubuntu 22.04).

1. **DNS** : dans Cloudflare, enregistrement A `chat` vers l'IP du VPS, proxy activé.
2. **Code** (en root) :
   ```bash
   git clone https://github.com/ktekdesign/youpii-chatbot.git /opt/youpii/src
   bash /opt/youpii/src/deploy/installer.sh
   ```
   Le script crée l'utilisateur `youpii`, l'environnement Python, une clé SSH réservée à
   Youpi (acceptée par root uniquement depuis 127.0.0.1), `/etc/youpii.env` et le service.
3. **Réglages** : remplir `/etc/youpii.env` (clés API, code d'accès, ISPConfig, Cloudflare),
   puis `systemctl restart youpii`.
4. **Utilisateur distant ISPConfig** : Système > Utilisateurs distants, fonctions client,
   sites web et bases de données, accès autorisé depuis `127.0.0.1`.
5. **Site public** : dans ISPConfig, créer le site `chat.<domaine>` (sans PHP), puis coller
   `deploy/apache-directives.conf` dans Options > Apache Directives (ou
   `deploy/nginx-directives.conf` si le serveur web est Nginx).
   Pour Apache, une seule fois : `a2enmod proxy proxy_http headers && systemctl reload apache2`.
6. Ouvrir `https://chat.<domaine>`.

Mises à jour : `git -C /opt/youpii/src pull && bash /opt/youpii/src/deploy/installer.sh`.
Journal : `journalctl -u youpii -f`.

À savoir :
- Un redémarrage du service ferme les conversations en cours (les sites restent).
- `/opt/youpii/donnees` contient les mots de passe des clients (`en_ligne.json`) :
  à sauvegarder, et à ne pas exposer.
- Mettez un code d'accès (`YOUPII_WEB_CODE`) tant qu'il n'y a ni comptes ni paiement :
  chaque conversation consomme des crédits API.

## Mise en ligne automatique (ISPConfig 3 + Cloudflare)

À la fin du parcours, Youpi met le site en ligne sur notre VPS et donne son adresse :

```bash
youpii creer-site --site studio-lagune --compte client@exemple.org   # entretien, génération, mise en ligne
youpii mettre-en-ligne studio-lagune            # seulement la mise en ligne d'un site déjà généré
youpii mettre-en-ligne studio-lagune --sous-domaine lagune --compte client@exemple.org
```

Rien n'est publié sans adresse e-mail vérifiée. Youpi prend, dans l'ordre, le compte vérifié
de la session du chat (ou le compte qui contient déjà le site), puis l'e-mail du brief s'il est
vérifié par code dans la session du chat. Sinon la mise en ligne est refusée. Dans le chat, la
vérification par code est alors lancée (e-mail du brief, ou une autre adresse au choix du
client) ; le client ISPConfig créé porte l'adresse vérifiée. Sans envoi d'e-mails configuré
(YOUPII_SMTP_*), aucune publication n'est possible et une alerte est envoyée. En ligne de
commande, dans un terminal, `mettre-en-ligne` lance la même vérification par code. En ligne de commande, `--compte`
doit être l'e-mail d'un compte vérifié (`youpii compte` pour en rattacher un).

Étapes, dans l'ordre :

1. **Cloudflare** : enregistrement A `<site>.<YOUPII_DOMAINE>` vers le VPS, proxy activé.
2. **ISPConfig** (API distante JSON) : client, site web PHP-FPM, utilisateur et base MySQL.
3. **Serveur** (SSH + WP-CLI) : WordPress en français, thème Youpi activé, mot de passe
   d'application pour Youpi. WP-CLI est installé dans `/usr/local/bin/wp` s'il manque.
4. **Publication** des pages de la dernière version, comme `youpii publier`.

Chaque étape faite est notée dans `versions/<site>/en_ligne.json`. Si une étape échoue,
corrigez puis relancez la même commande : Youpi reprend là où il s'était arrêté.
**Ce fichier contient les mots de passe du client (ISPConfig, base, admin WordPress) :
ne le partagez pas et ne le mettez pas dans Git.**

### Cœur WordPress commun

Tous les sites partagent un seul WordPress, à root et en lecture seule, dans `/opt/youpi-wp/<version>`
(`YOUPII_WP_COMMUN=1`, réglage par défaut). Chaque site garde chez lui sa configuration
(`private/wp-config.php`, 600, hors du dossier web), son `wp-content` (thème, extensions, médias,
langues), son `.htaccess` et de petits fichiers d'entrée (`index.php`, `wp-login.php`…) qui
chargent le cœur. `/wp-admin` et `/wp-includes` sont servis depuis le cœur par des directives
Apache que Youpi pose sur le site dans ISPConfig, avec le PHP-FPM du site (le code tourne
toujours sous l'utilisateur du site ; `open_basedir` reçoit `/opt/youpi-wp`). Gains : OPcache
partagé (le cœur ne prend sa place en mémoire qu'une fois) et environ 125 Mo de disque par site.
Le client garde ses extensions et ses thèmes ; seule la mise à jour de WordPress lui est retirée
(extension commune `/opt/youpi-wp/commun/mu-plugins/youpi-commun.php`).

Le cœur s'installe avec `deploy/preparer-serveur.sh`, puis se gère en root sur le serveur
(jamais par Youpi, dont la liste blanche SSH ne permet que de vérifier sa présence) :

```bash
youpi-wp-coeur lister                 # versions, liens current / current-pilote, sites
youpi-wp-coeur installer 7.3          # télécharge (sha1 vérifié), sans rien activer
youpi-wp-coeur pilote 7.3             # d'abord les sites pilotes (YOUPII_WP_COMMUN_PILOTES)
youpi-wp-coeur basculer 7.3           # puis tous les autres
youpi-wp-coeur retour 7.2 [pilote]    # en cas de souci
```

Chaque bascule sauvegarde d'abord les bases des sites concernés dans `/var/backups/youpi-wp/`,
remplace le lien d'un coup, recharge PHP-FPM, lance `wp core update-db` sur chaque site et
vérifie que sa page d'accueil répond. Une base mise à jour ne redescend pas toute seule : en cas
de retour, restaurer les sauvegardes. Un site passe sur la file pilote (ou en sort) à sa
prochaine mise en ligne par Youpi. Les sites déjà installés avec leur propre WordPress le
gardent. Médias : sur le disque du site pour l'instant (passage à Cloudflare R2 prévu, dans
l'extension commune, avec une clé détenue par Youpi seul).

### Prérequis sur le serveur

- ISPConfig 3.2 : *Système > Utilisateurs distants*, créer un utilisateur avec au moins les
  fonctions *Client functions*, *Sites web domain functions*, *Sites database functions*.
  Cocher « accès distant » et autoriser l'IP de la machine qui lance Youpi.
- Accès SSH en **root** par clé (Youpi lance WP-CLI au nom de l'utilisateur du site).
- Cloudflare : un jeton API avec les droits *Zone > DNS > Edit*, *Zone > Config Rules > Edit*,
  *Zone > Cache Rules > Edit*, *Zone > Cache Purge > Purge*, *Zone > SSL and Certificates > Edit*
  (certificats d'origine, mode strict) et *Zone > Zone WAF > Edit* (défi anti-robots sur
  wp-login.php et xmlrpc.php, règle « Youpi : défi anti-robots… ») sur la zone du domaine de base
  (et sur les zones des domaines propres des clients Pro).

Cache agressif : à chaque mise en ligne, Youpi pose deux règles de cache Cloudflare qui listent
tous les sites clients. Les pages HTML restent 7 jours en cache Cloudflare et 5 minutes dans le
navigateur, sauf administration, API, aperçus et visiteurs connectés. Les fichiers statiques
(CSS, JS, images, polices) restent 1 an. Le cache du site est vidé après chaque publication par
Youpi, et quand le client modifie son site dans l'admin WordPress : le thème appelle
`YOUPII_PURGE_URL/api/purge/<site>` (signature propre au site, demandes regroupées sur 10 s).
  Youpi ajoute chaque sous-domaine à une règle de configuration « SSL Flexible » (les autres
  sites de la zone gardent leur mode). Le HTTPS est servi par Cloudflare ; `wp-config.php`
  reçoit le réglage qui le fait reconnaître par WordPress.

### Variables d'environnement

| Variable | Rôle |
| --- | --- |
| `YOUPII_ISPC_URL` | ex. `https://vps.exemple.com:8080/remote/json.php` |
| `YOUPII_ISPC_USER`, `YOUPII_ISPC_PASSWORD` | Utilisateur distant ISPConfig |
| `YOUPII_CF_TOKEN`, `YOUPII_CF_ZONE_ID` | Jeton et identifiant de zone Cloudflare |
| `YOUPII_DOMAINE` | Domaine de base, ex. `youpii.africa` |
| `YOUPII_VPS_IP` | IP publique du VPS |
| `YOUPII_SSH_HOST`, `YOUPII_SSH_USER`, `YOUPII_SSH_KEY`, `YOUPII_SSH_PORT` | Facultatif (défaut : l'IP du VPS, root, clé par défaut, 22) |
| `YOUPII_ISPC_SERVER_ID` | Facultatif, serveur ISPConfig (défaut 1) |
| `YOUPII_ISPC_MAIL_SERVER_ID` | Facultatif, serveur ISPConfig des e-mails s'il est séparé (défaut : le même). Voir « Serveur mail séparé » |
| `YOUPII_ISPC_PHP_ID` | Facultatif, version PHP supplémentaire d'ISPConfig (défaut : PHP du serveur) |
| `YOUPII_ISPC_CLIENT_TEMPLATE` | Facultatif, modèle de client ISPConfig (limites) |
| `YOUPII_ISPC_WEB_PARAMS`, `YOUPII_ISPC_CLIENT_PARAMS` | Facultatif, fichiers JSON qui complètent les champs du site web et du client |
| `YOUPII_ISPC_VERIFY_TLS=0` | Si le panneau ISPConfig a un certificat auto-signé |
| `YOUPII_WP_PHP` | Facultatif, PHP utilisé par WP-CLI (ex. `/usr/bin/php8.2`) ; par défaut le premier PHP du serveur qui a mysqli |

Si ISPConfig refuse la création du site web (champ manquant), copiez les valeurs d'un site
créé à la main (table `web_domain`) dans le fichier `YOUPII_ISPC_WEB_PARAMS`.

### Lancement : sécurité, sauvegardes, e-mails

- **SSL strict** (`YOUPII_SSL=strict`, conseillé sur un serveur neuf) : la liaison Cloudflare -> serveur
  est chiffrée. Youpi demande une fois un certificat d'origine Cloudflare (15 ans) pour
  `<domaine>` et `*.<domaine>`, le garde dans `donnees/ssl/` (lisible par Youpi seulement), le
  pose sur chaque site dans ISPConfig, puis passe le site en « Full (strict) » chez Cloudflare.
  Les domaines Pro gérés dans Cloudflare reçoivent leur propre certificat d'origine.
- **Sauvegardes** : `sh deploy/sauvegarde.sh installer` (restic, chiffré, vers un stockage objet
  S3), puis une sauvegarde chaque nuit à 3 h ; `sh deploy/sauvegarde.sh test` pour une
  restauration d'essai. Garder le mot de passe restic hors du serveur.
- **E-mails** : les domaines Pro reçoivent MX, SPF, DKIM (clé créée par Youpi, signée par
  ISPConfig) et DMARC (`YOUPII_DMARC`, `YOUPII_SPF_EXTRA`, `YOUPII_DKIM_SELECTOR`).
  `sh deploy/verifier-email.sh [domaine]` vérifie le reverse DNS, les listes noires, le port 25
  et les enregistrements du domaine. Les e-mails de Youpi (codes) passent par `YOUPII_SMTP_*` :
  un service d'envoi (Brevo, Mailgun, SES) dont le domaine expéditeur est authentifié.
- **Ressources** : le conteneur est plafonné (`YOUPII_CPUS`, défaut 2 ; `YOUPII_RAM`, défaut 2g)
  pour ne jamais ralentir les sites clients du même serveur.
- **Secrets** (clés Anthropic/Pixabay, mots de passe ISPConfig/SMTP, jetons Cloudflare/Telegram,
  Turnstile, Sentry) : jamais en clair dans `/etc/youpii.env`. `youpi-secret NOM` les chiffre
  (systemd-creds, clé de la machine `/var/lib/systemd/credential.secret`, à copier hors du
  serveur) ; le service `youpi-secrets` les déchiffre en mémoire au démarrage, avant Docker,
  dans `/run/youpii/secrets` (uid 10001, 0400), monté sur `/run/secrets` dans le conteneur.
  Scripts et installation : `deploy/secrets/`. Youpi les lit dans ces fichiers (`youpii/coffre.py`) : ils ne sont ni dans les variables
  d'environnement ni dans `docker inspect`. Après un changement : `docker restart youpii`.
  Sans eux au démarrage, une alerte est envoyée.
- **Sites gourmands** : chaque site a ses plafonds, posés à la création et remis au passage en
  Pro. PHP à la demande, `YOUPII_PHP_PROCESSUS_GRATUIT` (3) / `_PRO` (6) processus au plus,
  `YOUPII_PHP_MEMOIRE_GRATUIT` (256M) / `_PRO` (512M) par requête, `YOUPII_PHP_DUREE_MAX` (60 s).
  Base : `YOUPII_DB_CONNEXIONS_MAX` (15) connexions simultanées par site (`ALTER USER ... WITH
  MAX_USER_CONNECTIONS`). WP-Cron désactivé dans chaque site (`DISABLE_WP_CRON`) et remplacé par
  `/etc/cron.d/youpi-wpcron` (toutes les 10 min, un site après l'autre, priorité basse). Un site
  qui dépasse ralentit lui-même au lieu de ralentir les autres. Sites existants : relancer
  `youpii mettre-en-ligne <site>` pour poser le cron et la limite de base.
- **Formulaires** : la limite anti-spam du formulaire de contact utilise la vraie IP du visiteur
  (en-tête `CF-Connecting-IP`, accepté seulement depuis les adresses de Cloudflare).

## Tests

```bash
pytest
```

Les tests tournent sans réseau : un faux client imite l'API Claude et un faux
serveur imite WordPress.

## Réglages

Toutes les valeurs par défaut de Youpi se changent par variable d'environnement : la liste
complète, avec les valeurs par défaut, est dans `deploy/youpii.env.exemple` (les lignes
commentées de « Réglages avancés »). Un test vérifie que toute nouvelle variable y figure.
Seuls restent fixés dans le code les éléments techniques : adresses des API, noms des
champs ISPConfig, textes des consignes de l'IA, style du thème.

| Variable | Rôle | Défaut |
| --- | --- | --- |
| `YOUPII_INTERVIEW_MODEL` | Modèle de l'entretien | `claude-haiku-5-5` |
| `YOUPII_BUILD_MODEL` | Modèle de génération et corrections | `claude-sonnet-5-5` |
| `YOUPII_PHOTO_MODEL` | Modèle qui choisit les photos | `claude-haiku-5-5` |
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
- La mise en ligne n'a pas encore été essayée sur un vrai ISPConfig ni un vrai compte Cloudflare.
- À venir : quotas, paiement Mobile Money.
