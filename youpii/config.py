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
