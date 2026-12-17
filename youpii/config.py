"""Réglages lus dans l'environnement, avec des valeurs par défaut sûres."""

import os

# Modèles choisis dans le document de conception : Haiku pour l'entretien
# (bon marché, conversationnel), Sonnet pour générer et corriger le site.
INTERVIEW_MODEL = os.environ.get("YOUPII_INTERVIEW_MODEL", "claude-haiku-5-5")
BUILD_MODEL = os.environ.get("YOUPII_BUILD_MODEL", "claude-sonnet-5-5")

# Dossier où sont rangées les versions successives d'un site (retour arrière).
VERSIONS_DIR = os.environ.get("YOUPII_VERSIONS_DIR", "versions")

# Modèle qui regarde les photos proposées et garde celle qui convient à la section.
PHOTO_MODEL = os.environ.get("YOUPII_PHOTO_MODEL", "claude-haiku-5-5")

# Offre commerciale affichée aux clients (accueil, chat, publication).
PRIX_AN = os.environ.get("YOUPII_PRIX_AN", "30 000 FCFA")  # formule domaine propre + e-mails
MOIS_GRATUITS = int(os.environ.get("YOUPII_MOIS_GRATUITS", "12"))  # durée gratuite sur sous-domaine
# Numéro WhatsApp de l'équipe (chiffres, indicatif compris), pour l'aide et le paiement.
WHATSAPP_SUPPORT = "".join(c for c in os.environ.get("YOUPII_WHATSAPP_SUPPORT", "") if c.isdigit())
# Instructions de paiement Mobile Money (texte libre), ex. « MTN MoMo 01 00 00 00 00 (Ktekdesign) ».
PAIEMENT_INFO = os.environ.get("YOUPII_PAIEMENT_INFO", "")
