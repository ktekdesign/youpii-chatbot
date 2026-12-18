"""Le « plan du site » : ce que l'IA renvoie, et que le code transforme en pages WordPress.

L'IA ne produit jamais de HTML. Elle choisit des sections dans un catalogue fermé
et remplit leurs champs. Le rendu en blocs Gutenberg est fait par `render.py`,
ce qui garantit des pages valides, rapides et modifiables.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field, field_validator

from . import config

# Limite de sécurité (coût et taille de réponse), pas un choix éditorial :
# toutes les pages demandées pendant l'entretien doivent être créées.
MAX_PAGES = config.PAGES_MAX

HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


# --- Briques communes -------------------------------------------------------


class Image(BaseModel):
    """Une image : soit envoyée par le client (url), soit à chercher en banque d'images."""

    url: str = Field(description="URL d'une photo envoyée par le client, ou chaîne vide.")
    recherche: str = Field(
        description="Mots-clés en anglais pour une banque d'images si url est vide, sinon chaîne vide."
    )
    alt: str = Field(description="Description courte de l'image, en français, pour l'accessibilité.")
    credit: str = Field(default="", description="Rempli par le code (auteur et banque d'images). Laisse vide.")


def iter_images(plan: "SitePlan"):
    """Parcourt toutes les images d'un plan, y compris celles des listes (équipe, galerie)."""
    for page in plan.pages:
        for section in page.sections:
            for value in section.__dict__.values():
                if isinstance(value, Image):
                    yield value
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, Image):
                            yield item
                        elif isinstance(getattr(item, "image", None), Image):
                            yield item.image


def is_remote(url: str) -> bool:
    return url.startswith(("http://", "https://"))


class Bouton(BaseModel):
    libelle: str = Field(description="Texte du bouton, 2 à 4 mots.")
    cible: Literal["whatsapp", "telephone", "email", "page"]
    valeur: str = Field(
        description="Numéro (whatsapp, telephone), adresse e-mail, ou slug de page (page)."
    )


ICONES = (
    "web", "mobile", "panier", "marketing", "cloud", "serveur", "design", "photo", "ecole", "sante",
    "cuisine", "transport", "outil", "conseil", "securite", "etoile", "equipe", "argent", "maison", "coeur",
)
Icone = Literal[ICONES]


class Element(BaseModel):
    titre: str
    description: str
    icone: Icone = Field(default="etoile", description="Icône qui illustre l'élément, choisie dans la liste.")


# --- Catalogue de sections ---------------------------------------------------
# Chaque section a un champ `type` fixe : c'est ce qui permet à l'IA de choisir
# et au code de savoir comment la dessiner.


class Accroche(BaseModel):
    """Grande bannière en haut de page : promesse, bouton principal, photo."""

    type: Literal["accroche"]
    surtitre: str = Field(default="", description="Petite étiquette au-dessus du titre, ex. « Agence digitale à Cotonou ».")
    titre: str = Field(description="Promesse claire, 4 à 10 mots, centrée sur le bénéfice pour le client.")
    sous_titre: str
    bouton: Bouton = Field(description="Action principale : contacter (WhatsApp de préférence).")
    bouton_secondaire: Bouton | None = Field(default=None, description="Action secondaire, ex. voir les services.")
    atouts: list[str] = Field(
        default_factory=list,
        description="2 ou 3 faits courts tirés du brief (ville, horaires, services). Jamais de promesse inventée.",
    )
    image: Image


class APropos(BaseModel):
    """Texte de présentation à côté d'une image."""

    type: Literal["a_propos"]
    titre: str
    paragraphes: list[str]
    points: list[str] = Field(default_factory=list, description="2 à 6 points forts très courts (2 à 4 mots), tirés du brief.")
    bouton: Bouton | None = None
    image: Image
    image_a_droite: bool


class Services(BaseModel):
    """Grille de services (TPE) ou de programmes (ONG), 3 à 6 éléments."""

    type: Literal["services"]
    titre: str
    introduction: str
    elements: list[Element]
    bouton: Bouton | None = Field(default=None, description="Bouton sous les cartes, ex. demander un devis.")


class Etapes(BaseModel):
    """Comment travailler avec le client, en 3 ou 4 étapes simples (contact, échange, devis...)."""

    type: Literal["etapes"]
    titre: str
    elements: list[Element] = Field(description="Étapes génériques, sans délai ni prix inventés.")


class Chiffres(BaseModel):
    """Chiffres clés. Uniquement avec des chiffres donnés par le client."""

    type: Literal["chiffres"]
    titre: str
    elements: list[Element] = Field(
        description="titre = le chiffre (ex. « 1 200 »), description = ce qu'il mesure."
    )


class Membre(BaseModel):
    nom: str
    role: str
    image: Image


class Equipe(BaseModel):
    type: Literal["equipe"]
    titre: str
    membres: list[Membre]


class Temoignage(BaseModel):
    citation: str
    auteur: str


class Temoignages(BaseModel):
    """Avis de clients ou bénéficiaires. Uniquement des témoignages réels fournis."""

    type: Literal["temoignages"]
    titre: str
    elements: list[Temoignage]


class Galerie(BaseModel):
    type: Literal["galerie"]
    titre: str
    images: list[Image]


class QuestionReponse(BaseModel):
    question: str
    reponse: str


class Faq(BaseModel):
    type: Literal["faq"]
    titre: str
    elements: list[QuestionReponse]


class AppelAction(BaseModel):
    """Bandeau coloré qui pousse à agir (contacter, commander, rejoindre)."""

    type: Literal["appel_action"]
    titre: str
    texte: str
    bouton: Bouton


class Contact(BaseModel):
    type: Literal["contact"]
    titre: str
    adresse: str
    telephone: str
    whatsapp: str
    email: str
    horaires: list[str] = Field(description="Une ligne par jour ou plage, ex. « Lun-Ven : 8h-18h ».")
    formulaire: bool = Field(default=True, description="Afficher le formulaire de contact (oui en général).")


class Don(BaseModel):
    """Appel aux dons pour une ONG, avec numéro Mobile Money."""

    type: Literal["don"]
    titre: str
    texte: str
    numero_mobile_money: str
    operateur: str = Field(description="Ex. « MTN MoMo », « Moov Money », « Celtiis Cash ».")


class Actualites(BaseModel):
    """Liste automatique des derniers articles du site."""

    type: Literal["actualites"]
    titre: str
    nombre: Literal[3, 6, 9, 12] = Field(description="Articles par page.")
    pagination: bool = Field(
        default=True,
        description="Pages numérotées sous les articles. true sur la page Blog/Actualités, "
        "false pour un simple aperçu des derniers articles (ex. sur l'accueil).",
    )


Section = Annotated[
    Union[
        Accroche,
        APropos,
        Services,
        Etapes,
        Chiffres,
        Equipe,
        Temoignages,
        Galerie,
        Faq,
        AppelAction,
        Contact,
        Don,
        Actualites,
    ],
    Field(discriminator="type"),
]

SECTION_TYPES = [
    "accroche",
    "a_propos",
    "services",
    "etapes",
    "chiffres",
    "equipe",
    "temoignages",
    "galerie",
    "faq",
    "appel_action",
    "contact",
    "don",
    "actualites",
]


# --- Plan complet ------------------------------------------------------------


# Polices proposées (Google Fonts). Titres : caractère ; texte : lisibilité.
POLICES_TITRES = Literal[
    "", "Poppins", "Montserrat", "Raleway", "Outfit", "Space Grotesk", "Oswald", "Bebas Neue",
    "Playfair Display", "DM Serif Display", "Lora", "Merriweather", "Nunito", "Fredoka",
]
POLICES_TEXTE = Literal["", "Inter", "Open Sans", "Lato", "Roboto", "DM Sans", "Source Sans 3", "Nunito", "Poppins", "Lora"]


class Style(BaseModel):
    couleur_principale: str = Field(description="Couleur hexadécimale, ex. « #1F7A4D ».")
    couleur_secondaire: str = Field(description="Couleur hexadécimale, ex. « #F2B705 ».")
    ambiance: Literal["moderne", "classique", "chaleureux"]
    entete: Literal["sombre", "clair"] = Field(default="sombre", description="En-tête et pied de page sombres ou clairs.")
    coins: Literal["arrondis", "droits"] = Field(default="arrondis", description="Cartes et boutons arrondis ou droits.")
    couleur_fonce: str = Field(
        default="#0B0F19",
        description="Couleur des fonds sombres (en-tête, bannières, pied de page). Très foncée : "
        "noir bleuté, bleu nuit, vert forêt, bordeaux, brun...",
    )
    police_titres: POLICES_TITRES = Field(default="", description="Police des titres. Vide = selon l'ambiance.")
    police_texte: POLICES_TEXTE = Field(default="", description="Police du texte. Vide = selon l'ambiance.")
    accroche: Literal["photo", "centre", "partage", "couleur"] = Field(
        default="photo",
        description="Bannière d'accueil : photo (grande photo assombrie, texte à gauche), centre (grande "
        "photo, texte centré), partage (fond clair, texte à gauche et photo à droite), couleur (aplat ou "
        "dégradé de couleur, sans photo).",
    )
    cartes: Literal["ombre", "bordure", "teinte"] = Field(
        default="ombre", description="Cartes : blanches avec ombre, avec simple bordure, ou sur fond teinté."
    )
    boutons: Literal["degrade", "plein"] = Field(default="degrade", description="Boutons en dégradé ou en couleur unie.")
    titres: Literal["normal", "majuscules"] = Field(default="normal", description="Titres en casse normale ou en majuscules.")
    entete_disposition: Literal["classique", "centre", "capsule"] = Field(
        default="classique", description="En-tête : classique (nom à gauche, menu à droite), centre (nom centré "
        "au-dessus du menu), capsule (barre arrondie flottante).")
    separateurs: Literal["aucun", "biais", "arrondi"] = Field(
        default="aucun", description="Transitions entre sections colorées : nettes, en biais, ou blocs arrondis.")
    rythme: Literal["normal", "aere", "compact"] = Field(default="normal", description="Espacement des sections.")
    articles: Literal["cartes", "liste"] = Field(
        default="cartes", description="Blog, actualités et archives : articles en cartes (grille) ou en liste.")

    @field_validator("couleur_fonce")
    @classmethod
    def _dark(cls, value: str) -> str:
        if not HEX_COLOR.match(value):
            raise ValueError(f"couleur invalide : {value!r} (attendu #RRGGBB)")
        return value.upper()

    @field_validator("couleur_principale", "couleur_secondaire")
    @classmethod
    def _hex(cls, value: str) -> str:
        if not HEX_COLOR.match(value):
            raise ValueError(f"couleur invalide : {value!r} (attendu #RRGGBB)")
        return value.upper()


class Page(BaseModel):
    titre: str
    slug: str = Field(description="Minuscules, chiffres et tirets. La page d'accueil a le slug « accueil ».")
    description: str = Field(default="", description="Description pour Google (balise meta description) : "
                             "une phrase de 120 à 155 caractères, avec l'activité et la ville, qui donne envie de cliquer.")
    parent: str = Field(default="", description="Slug d'une page du menu principal sous laquelle cette page "
                        "apparaît en sous-menu (au survol). Vide = page du menu principal.")
    sections: list[Section]

    @field_validator("slug")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
            raise ValueError(f"slug invalide : {value!r}")
        return value


# --- Suivi publicitaire (pixels) -----------------------------------------------

# Identifiants publics des outils de publicité : ils sont visibles dans le code de toute page
# qui les utilise. Les jetons secrets (API Conversions de Meta, Events API de TikTok) ne
# passent jamais par le chat : le client les colle dans l'admin WordPress (Réglages > Publicité).
SUIVI_FORMATS = {
    "meta_pixel": (re.compile(r"^[0-9]{10,20}$"), "le pixel Meta est un nombre de 15 ou 16 chiffres"),
    "google_analytics": (re.compile(r"^G-[A-Z0-9]{4,16}$"), "l'identifiant Google Analytics commence par G- (ex. G-AB12CD34EF)"),
    "google_ads": (re.compile(r"^AW-[0-9]{6,15}$"), "l'identifiant Google Ads commence par AW- suivi de chiffres"),
    "google_ads_conversion": (re.compile(r"^[A-Za-z0-9_-]{4,40}$"), "l'étiquette de conversion Google Ads ne contient que lettres, chiffres, - et _"),
    "tiktok_pixel": (re.compile(r"^[A-Z0-9]{15,25}$"), "le pixel TikTok est un code de 20 lettres et chiffres environ"),
    "google_tag_manager": (re.compile(r"^GTM-[A-Z0-9]{4,10}$"), "l'identifiant Google Tag Manager commence par GTM-"),
}


class Suivi(BaseModel):
    """Identifiants de suivi publicitaire du site. Chaîne vide = outil non utilisé.
    Ne jamais inventer : seulement ce que le client a donné."""

    meta_pixel: str = Field(default="", description="Identifiant du pixel Meta (Facebook/Instagram), ex. 123456789012345.")
    google_analytics: str = Field(default="", description="Identifiant de mesure Google Analytics 4, ex. G-AB12CD34EF.")
    google_ads: str = Field(default="", description="Identifiant Google Ads, ex. AW-123456789.")
    google_ads_conversion: str = Field(default="", description="Étiquette de la conversion Google Ads « prospect » (formulaire), ex. AbC-D_efG.")
    tiktok_pixel: str = Field(default="", description="Code du pixel TikTok, ex. C9ABCDEF0123456789AB.")
    google_tag_manager: str = Field(default="", description="Conteneur Google Tag Manager, ex. GTM-AB12CD.")

    @field_validator("*", mode="before")
    @classmethod
    def _clean(cls, value, info):
        value = re.sub(r"\s+", "", str(value or ""))
        if info.field_name != "google_ads_conversion":
            value = value.upper()
        if info.field_name == "google_ads" and value and not value.startswith("AW-") and value.isdigit():
            value = "AW-" + value
        if value:
            pattern, hint = SUIVI_FORMATS[info.field_name]
            if not pattern.match(value):
                raise ValueError(f"identifiant invalide : {hint}")
        return value

    def actif(self) -> bool:
        return any(self.model_dump().values())


class SitePlan(BaseModel):
    nom: str
    slogan: str
    langue: Literal["fr", "en", "pt", "pt-BR"]
    style: Style
    pages: list[Page]
    a_completer: list[str] = Field(
        description="Informations manquantes que le client doit fournir. Liste vide si rien ne manque."
    )
    suivi: Suivi = Field(
        default_factory=Suivi,
        description="Pixels publicitaires. Recopié du brief par le code : ne le change que si le client "
                    "donne ou retire lui-même un identifiant.",
    )

    @field_validator("pages")
    @classmethod
    def _pages(cls, pages: list[Page]) -> list[Page]:
        if not pages:
            raise ValueError("le site doit avoir au moins une page")
        if pages[0].slug != "accueil":
            raise ValueError("la première page doit être l'accueil (slug « accueil »)")
        slugs = [p.slug for p in pages]
        if len(slugs) != len(set(slugs)):
            raise ValueError("deux pages ont le même slug")
        if len(pages) > MAX_PAGES:
            raise ValueError(f"{MAX_PAGES} pages au maximum")
        # Sous-menus sur un seul niveau : le parent doit être une page du menu principal.
        top = {p.slug for p in pages if not p.parent}
        for page in pages:
            if page.parent and (page.parent == page.slug or page.parent not in top or page.slug == "accueil"):
                page.parent = ""
        return pages


# --- Résultat de l'entretien --------------------------------------------------


class Coordonnees(BaseModel):
    telephone: str
    whatsapp: str
    email: str
    adresse: str


class Brief(BaseModel):
    """Ce que l'entretien guidé a appris sur le client. Champ vide = information non donnée."""

    nom: str
    type_structure: Literal["tpe", "ong", "autre"]
    activite: str
    ville: str
    pays: str
    services_ou_programmes: list[str]
    public_cible: str
    coordonnees: Coordonnees
    horaires: list[str]
    couleurs_souhaitees: str
    langue: Literal["fr", "en", "pt", "pt-BR"]
    pages_souhaitees: list[str]
    photos: list[str] = Field(description="URL des photos envoyées par le client.")
    site_reference: str = Field(default="", description="Adresse d'un site web que le client aime, pour s'inspirer du style.")
    suivi: Suivi = Field(default_factory=Suivi, description="Pixels publicitaires donnés par le client (facultatif).")
    autres_informations: str
