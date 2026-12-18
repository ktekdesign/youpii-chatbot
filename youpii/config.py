"""Réglages lus dans l'environnement, avec des valeurs par défaut sûres."""

import os

from . import coffre

# Modèles choisis dans le document de conception : Haiku pour l'entretien
# (bon marché, conversationnel), Sonnet pour générer et corriger le site.
INTERVIEW_MODEL = os.environ.get("YOUPII_INTERVIEW_MODEL", "claude-haiku-5-5")
BUILD_MODEL = os.environ.get("YOUPII_BUILD_MODEL", "claude-sonnet-5-5")

# Dossier où sont rangées les versions successives d'un site (retour arrière).
VERSIONS_DIR = os.environ.get("YOUPII_VERSIONS_DIR", "versions")

# Modèle qui regarde les photos proposées et garde celle qui convient à la section.
PHOTO_MODEL = os.environ.get("YOUPII_PHOTO_MODEL", "claude-haiku-5-5")

# Offre commerciale affichée aux clients (accueil, chat, publication).
# Prix de l'offre Pro (domaine propre, e-mails, modifications avec Youpi). YOUPII_PRIX_AN reste accepté.
DEVISE = os.environ.get("YOUPII_DEVISE", "FCFA")
_prix = (os.environ.get("YOUPII_PRO_PRIX") or os.environ.get("YOUPII_PRIX_AN") or "30 000").strip()
# « 30 000 » devient « 30 000 FCFA » : la devise est toujours affichée.
PRIX_AN = _prix if any(c.isalpha() for c in _prix) else f"{_prix} {DEVISE}"
MOIS_GRATUITS = int(os.environ.get("YOUPII_MOIS_GRATUITS", "12"))  # durée gratuite sur sous-domaine
# Numéro WhatsApp de l'équipe (chiffres, indicatif compris), pour l'aide et le paiement.
WHATSAPP_SUPPORT = "".join(c for c in os.environ.get("YOUPII_WHATSAPP_SUPPORT", "") if c.isdigit())
# Instructions de paiement Mobile Money (texte libre), ex. « MTN MoMo 01 00 00 00 00 (Ktekdesign) ».
PAIEMENT_INFO = os.environ.get("YOUPII_PAIEMENT_INFO", "")

# Offre Pro
PRO_MOIS = int(os.environ.get("YOUPII_PRO_MOIS", "12"))  # durée payée
PRO_EMAILS = int(os.environ.get("YOUPII_PRO_EMAILS", "5"))  # boîtes e-mail par site
# Extensions de domaine acceptées pour l'offre Pro, ex. « com,net,org,bj,africa ». Vide = toutes.
PRO_EXTENSIONS = [x.strip().lower().lstrip(".") for x in os.environ.get("YOUPII_PRO_EXTENSIONS", "").split(",") if x.strip()]
PRO_EMAIL_GO = float(os.environ.get("YOUPII_PRO_EMAIL_GO", "5"))  # taille maximale d'une boîte, en Go
# Serveur de messagerie des clients (IMAP/SMTP, enregistrement MX) et adresse du webmail.
MAIL_HOTE = os.environ.get("YOUPII_MAIL_HOTE", "")
WEBMAIL_URL = os.environ.get("YOUPII_WEBMAIL_URL", "")
# Liaison Cloudflare -> serveur : « strict » (chiffrée, certificat d'origine Cloudflare posé sur
# chaque site ; le jeton Cloudflare doit avoir « SSL and Certificates : Edit ») ou « flexible »
# (en clair entre Cloudflare et le serveur, ancien fonctionnement).
SSL_MODE = "strict" if os.environ.get("YOUPII_SSL", "flexible").strip().lower() == "strict" else "flexible"
# Délivrabilité des e-mails des domaines Pro : SPF (ajout possible, ex. « include:spf.brevo.com »
# si le serveur relaie son courrier), politique DMARC, sélecteur DKIM.
SPF_EXTRA = os.environ.get("YOUPII_SPF_EXTRA", "").strip()
DMARC = os.environ.get("YOUPII_DMARC", "v=DMARC1; p=quarantine; adkim=r; aspf=r").strip()
DKIM_SELECTOR = os.environ.get("YOUPII_DKIM_SELECTOR", "default").strip() or "default"

# Expiration : rappels par e-mail N jours avant la fin, suppression des sites gratuits expirés.
RAPPELS_JOURS = [int(x) for x in os.environ.get("YOUPII_RAPPELS_JOURS", "30,7,1").split(",") if x.strip()]
GRACE_JOURS = int(os.environ.get("YOUPII_GRATUIT_GRACE_JOURS", "0"))  # délai après la fin avant suppression
# Offre Pro non renouvelée : site et e-mails suspendus après ce délai, puis supprimés.
PRO_GRACE_JOURS = int(os.environ.get("YOUPII_PRO_GRACE_JOURS", "0"))  # délai après la fin avant suspension
PRO_SUPPRESSION_JOURS = int(os.environ.get("YOUPII_PRO_SUPPRESSION_JOURS", "365"))  # après la fin, avant suppression
EXPIRATION_AUTO = os.environ.get("YOUPII_EXPIRATION_AUTO", "0") == "1"  # tâche quotidienne dans le chat

# Dépenses d'IA (dollars) et quotas par client. 0 = pas de plafond.
BUDGET_JOUR_USD = float(os.environ.get("YOUPII_BUDGET_JOUR_USD", "10"))  # tout le service, par jour
BUDGET_CONVERSATION_USD = float(os.environ.get("YOUPII_BUDGET_CONVERSATION_USD", "0.30"))
# Création du site comptée dans le plafond de la conversation (1) ou seulement dans celui du site (0).
BUDGET_CONVERSATION_CREATION = os.environ.get("YOUPII_BUDGET_CONVERSATION_CREATION", "0") == "1"
BUDGET_SITE_AN_USD = float(os.environ.get("YOUPII_BUDGET_SITE_AN_USD", "10"))  # par site, 365 jours glissants
MODIFICATIONS_MOIS = int(os.environ.get("YOUPII_MODIFICATIONS_MOIS", "30"))  # par client (compte), par mois
SITES_GRATUITS_MAX = int(os.environ.get("YOUPII_SITES_GRATUITS_MAX", "1"))  # par client, au total
# Vérification de l'adresse e-mail (code) avant le début du chat (1) ou seulement avant la publication (0).
VERIFICATION_AVANT_CHAT = os.environ.get("YOUPII_VERIFICATION_AVANT_CHAT", "1") == "1"
# Part du budget du jour gardée pour les clients qui ont déjà un site (0,3 = les nouveaux
# visiteurs s'arrêtent à 70 % du budget du jour).
BUDGET_RESERVE_CLIENTS = float(os.environ.get("YOUPII_BUDGET_RESERVE_CLIENTS", "0.3"))
# Conversations par jour : par adresse IP et par adresse e-mail vérifiée.
CONVERSATIONS_PAR_JOUR_IP = int(os.environ.get("YOUPII_CONVERSATIONS_PAR_JOUR_IP", "40"))
CONVERSATIONS_PAR_JOUR_EMAIL = int(os.environ.get("YOUPII_CONVERSATIONS_PAR_JOUR_EMAIL", "6"))
# Domaines d'adresses jetables refusés (liste séparée par des virgules ; remplace la liste par défaut).
DOMAINES_JETABLES = {d.strip().lower() for d in (os.environ.get("YOUPII_DOMAINES_JETABLES") or (
    "mailinator.com,yopmail.com,yopmail.fr,yopmail.net,guerrillamail.com,guerrillamail.net,sharklasers.com,"
    "grr.la,10minutemail.com,10minutemail.net,temp-mail.org,tempmail.com,tempmail.net,temp-mail.io,"
    "trashmail.com,trashmail.de,getnada.com,nada.email,dispostable.com,maildrop.cc,throwawaymail.com,"
    "mohmal.com,emailondeck.com,fakeinbox.com,mailnesia.com,minuteinbox.com,tempail.com,1secmail.com,"
    "1secmail.org,1secmail.net,moakt.com,spamgourmet.com,burnermail.io,mail.tm,mailpoof.com,tempr.email,"
    "discard.email,mintemail.com,mytemp.email,tmpmail.org,tmpmail.net,emailfake.com,crazymailing.com,"
    "inboxkitten.com,mailcatch.com,spambox.us,jetable.org,mail-temp.com,tempinbox.com,getairmail.com"
)).split(",") if d.strip()}
# Messages sans rapport avec le site tolérés par conversation avant de la fermer.
HORS_SUJET_MAX = int(os.environ.get("YOUPII_HORS_SUJET_MAX", "3"))

# Bannière « créé gratuitement avec Youpi » des sites gratuits (Worker Cloudflare, `youpii banniere`).
BANNIERE = os.environ.get("YOUPII_BANNIERE", "1") == "1"  # 1 = mise à jour au passage en Pro
BANNIERE_URL = os.environ.get("YOUPII_BANNIERE_URL", "")  # lien du bouton ; vide = https://chat.<domaine>
BANNIERE_JOURS = int(os.environ.get("YOUPII_BANNIERE_JOURS", "30"))  # la bannière fermée revient après
BANNIERE_WORKER = os.environ.get("YOUPII_BANNIERE_WORKER", "youpi-banniere")

# Adresse qui reçoit les alertes (mise en ligne en échec...). Vide = journal seulement.
ALERTE_EMAIL = os.environ.get("YOUPII_ALERTE_EMAIL", "")
# Alertes aussi sur Telegram : jeton du bot (@BotFather) et discussion qui les reçoit
# (`youpii telegram` affiche l'identifiant après un message envoyé au bot).
TELEGRAM_TOKEN = coffre.lire("YOUPII_TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("YOUPII_TELEGRAM_CHAT_ID", "").strip()
# Une même alerte n'est renvoyée qu'après ce délai (secondes) : pas de rafale.
ALERTE_DELAI = int(os.environ.get("YOUPII_ALERTE_DELAI", "1800"))
# Suivi des erreurs Sentry (ou GlitchTip) : vide = désactivé.
SENTRY_DSN = coffre.lire("YOUPII_SENTRY_DSN")
# Pause avant le nouvel essai automatique d'une mise en ligne en échec (secondes)
REESSAI_SECONDES = int(os.environ.get("YOUPII_REESSAI_SECONDES", "30"))
# Adresse de Youpi vue depuis les sites WordPress (même VPS) : le thème y demande de vider
# le cache Cloudflare quand le client modifie son site dans l'admin. Vide = désactivé.
PURGE_URL = os.environ.get("YOUPII_PURGE_URL", f"http://127.0.0.1:{os.environ.get('YOUPII_WEB_PORT', '8000')}")

# Plafonds par site, pour qu'un site gourmand ne ralentisse pas les autres (voir README).
# Processus PHP simultanés, mémoire par requête, durée maximale d'une requête (secondes).
PHP_PROCESSUS_GRATUIT = int(os.environ.get("YOUPII_PHP_PROCESSUS_GRATUIT", "3"))
PHP_PROCESSUS_PRO = int(os.environ.get("YOUPII_PHP_PROCESSUS_PRO", "6"))
PHP_MEMOIRE_GRATUIT = os.environ.get("YOUPII_PHP_MEMOIRE_GRATUIT", "256M").strip()
PHP_MEMOIRE_PRO = os.environ.get("YOUPII_PHP_MEMOIRE_PRO", "512M").strip()
PHP_DUREE_MAX = int(os.environ.get("YOUPII_PHP_DUREE_MAX", "60"))
# Connexions simultanées à MariaDB par site (0 = pas de limite).
DB_CONNEXIONS_MAX = int(os.environ.get("YOUPII_DB_CONNEXIONS_MAX", "15"))

# Disque par site (Mo, quota ISPConfig) : site gratuit, site Pro.
DISQUE_GRATUIT_MO = int(os.environ.get("YOUPII_DISQUE_GRATUIT_MO", "1024"))
DISQUE_PRO_MO = int(os.environ.get("YOUPII_DISQUE_PRO_MO", "1024"))
# Jours de journaux Apache gardés par site.
JOURNAUX_JOURS = int(os.environ.get("YOUPII_JOURNAUX_JOURS", "10"))
# Tâches planifiées de WordPress lancées par le système toutes les N minutes.
WPCRON_MINUTES = int(os.environ.get("YOUPII_WPCRON_MINUTES", "10"))

# Cœur WordPress commun à tous les sites (voir youpii/wp_commun.py et README) : 1 = les
# nouveaux sites l'utilisent (les sites déjà installés autrement gardent leur WordPress).
WP_COMMUN = os.environ.get("YOUPII_WP_COMMUN", "1").strip().lower() in ("1", "oui", "true", "yes")
WP_COMMUN_DIR = os.environ.get("YOUPII_WP_COMMUN_DIR", "/opt/youpi-wp").strip()
# Socket PHP-FPM du site ({id} = numéro du site dans ISPConfig) : ISPConfig n'a pas de variable.
WP_COMMUN_SOCKET = os.environ.get("YOUPII_WP_COMMUN_SOCKET", "/var/lib/php8.4-fpm/web{id}.sock").strip()
# Sites pilotes (adresses séparées par des virgules) : ils passent avant les autres sur une
# nouvelle version de WordPress (youpi-wp-coeur pilote VERSION).
WP_COMMUN_PILOTES = {d.strip().lower() for d in os.environ.get("YOUPII_WP_COMMUN_PILOTES", "").split(",") if d.strip()}

# Cache Cloudflare des sites : pages (jours en périphérie, secondes dans le navigateur),
# fichiers statiques (jours).
CACHE_PAGES_JOURS = int(os.environ.get("YOUPII_CACHE_PAGES_JOURS", "7"))
CACHE_NAVIGATEUR_SECONDES = int(os.environ.get("YOUPII_CACHE_NAVIGATEUR_SECONDES", "300"))
CACHE_STATIQUES_JOURS = int(os.environ.get("YOUPII_CACHE_STATIQUES_JOURS", "365"))

# Chat : longueur d'un message, messages par conversation (coût de l'IA borné), durée de
# conservation d'une conversation inactive (la politique de confidentialité annonce 24 h),
# conversations par adresse IP et par heure, pages par site.
MESSAGE_MAX_CARACTERES = int(os.environ.get("YOUPII_MESSAGE_MAX_CARACTERES", "2000"))
MESSAGES_MAX = int(os.environ.get("YOUPII_MESSAGES_MAX", "80"))
CONVERSATION_HEURES = float(os.environ.get("YOUPII_CONVERSATION_HEURES", "24"))
CONVERSATIONS_PAR_HEURE = int(os.environ.get("YOUPII_CONVERSATIONS_PAR_HEURE", "20"))
PAGES_MAX = int(os.environ.get("YOUPII_PAGES_MAX", "12"))
# Délai (s) qui regroupe les modifications faites d'affilée dans l'admin avant de vider le cache.
PURGE_DELAI = float(os.environ.get("YOUPII_PURGE_DELAI", "10"))

# Codes de vérification par e-mail : validité (minutes), essais par code, envois par heure.
CODE_MINUTES = int(os.environ.get("YOUPII_CODE_MINUTES", "15"))
CODE_ESSAIS = int(os.environ.get("YOUPII_CODE_ESSAIS", "5"))
CODES_PAR_HEURE = int(os.environ.get("YOUPII_CODES_PAR_HEURE", "3"))

# Site exemple du client : taille lue au maximum (octets), feuilles de style lues, pages lues
# par l'IA (outil web_fetch, chaque lecture est facturée).
SITE_EXEMPLE_MAX_OCTETS = int(os.environ.get("YOUPII_SITE_EXEMPLE_MAX_OCTETS", "1500000"))
SITE_EXEMPLE_MAX_CSS = int(os.environ.get("YOUPII_SITE_EXEMPLE_MAX_CSS", "6"))
WEB_FETCH_MAX = int(os.environ.get("YOUPII_WEB_FETCH_MAX", "2"))

# Indicatif téléphonique par défaut des numéros saisis sans indicatif (229 = Bénin).
INDICATIF_PAYS = "".join(c for c in os.environ.get("YOUPII_INDICATIF_PAYS", "229") if c.isdigit()) or "229"

# Adresse d'écoute par défaut de « youpii web ».
WEB_HOTE = os.environ.get("YOUPII_WEB_HOTE", "127.0.0.1").strip() or "127.0.0.1"
WEB_PORT = int(os.environ.get("YOUPII_WEB_PORT", "8000"))

# Sites des clients : bandeau de consentement avant de charger les pixels publicitaires
# (Meta, Google, TikTok). 0 = pixels chargés dès l'arrivée du visiteur.
SUIVI_BANDEAU = os.environ.get("YOUPII_SUIVI_BANDEAU", "1").strip() != "0"

# Identifiant du pixel Meta (Facebook) : chargé seulement après acceptation de la politique.
META_PIXEL = "".join(c for c in os.environ.get("YOUPII_META_PIXEL", "") if c.isdigit())
# Préfixe des événements personnalisés du pixel (YoupiStartChat, YoupiSiteGenerated...). Vide = anciens noms.
PIXEL_PREFIXE = "".join(c for c in os.environ.get("YOUPII_PIXEL_PREFIXE", "Youpi") if c.isalnum())
# Valeur de l'offre Pro envoyée avec YoupiUpgradeClick : par défaut, le nombre du prix affiché
# (YOUPII_PRO_PRIX), pour suivre automatiquement tout changement de prix. Devise ISO 4217.
PIXEL_DEVISE = (os.environ.get("YOUPII_PIXEL_DEVISE", "XOF").strip().upper() or "XOF")[:3]
_valeur = os.environ.get("YOUPII_PRO_PRIX_VALEUR", "").strip() or "".join(c for c in _prix if c.isdigit())
PRO_PRIX_VALEUR = float(_valeur.replace(",", ".")) if _valeur else 0.0

# Paiement en ligne de l'offre Pro par FedaPay. Clés secrètes (YOUPII_FEDAPAY_SECRET_KEY,
# YOUPII_FEDAPAY_WEBHOOK_SECRET) : avec youpi-secret, jamais ici.
FEDAPAY_ENV = "live" if os.environ.get("YOUPII_FEDAPAY_ENV", "sandbox").strip().lower() == "live" else "sandbox"
FEDAPAY_API_URL = os.environ.get("YOUPII_FEDAPAY_API_URL", "").strip()  # vide = selon YOUPII_FEDAPAY_ENV
FEDAPAY_DEVISE = (os.environ.get("YOUPII_FEDAPAY_DEVISE", "XOF").strip().upper() or "XOF")[:3]
# Adresse publique du chat (retour après paiement). Vide = https://chat.<YOUPII_DOMAINE>.
CHAT_URL = os.environ.get("YOUPII_CHAT_URL", "").strip().rstrip("/")
# Paiements en ligne lancés au plus par conversation (contre les abus).
PAIEMENTS_PAR_CONVERSATION = int(os.environ.get("YOUPII_PAIEMENTS_PAR_CONVERSATION", "5"))
# Choix du nom de domaine avant le paiement de l'offre Pro : disponibilité par RDAP (annuaire
# IANA), sinon par DNS (DNS sur HTTPS) ; extensions proposées quand le nom voulu est pris.
RDAP_BOOTSTRAP = os.environ.get("YOUPII_RDAP_BOOTSTRAP", "https://data.iana.org/rdap/dns.json").strip()
DOH_URL = os.environ.get("YOUPII_DOH_URL", "https://cloudflare-dns.com/dns-query").strip()
DOMAINE_EXTENSIONS_SUGGEREES = [x.strip().lower().lstrip(".") for x in os.environ.get(
    "YOUPII_DOMAINE_EXTENSIONS_SUGGEREES", "com,bj,net,africa").split(",") if x.strip()]
DOMAINES_VERIFS_PAR_CONVERSATION = int(os.environ.get("YOUPII_DOMAINES_VERIFS_PAR_CONVERSATION", "15"))
