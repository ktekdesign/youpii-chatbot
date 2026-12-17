"""Les appels à l'API Claude : entretien guidé, génération du plan, corrections.

- L'entretien utilise Claude Haiku 5.5 : conversation courte, coût très faible.
- La génération et les corrections utilisent Claude Sonnet 5.5, avec une sortie
  structurée qui force le respect du schéma SitePlan.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

import anthropic
from pydantic import ValidationError

from . import config, phones
from .plan import Brief, SitePlan

# Repli automatique côté serveur si Sonnet 5.5 refuse une demande par sécurité.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

log = logging.getLogger("youpii")


class YoupiiError(RuntimeError):
    """Erreur présentable au client, en français."""


# --- Consignes (gardées identiques d'un appel à l'autre pour profiter du cache) ---

INTERVIEW_SYSTEM = """Tu es Youpii, l'assistant qui aide les petites entreprises et les ONG \
d'Afrique de l'Ouest et centrale à créer leur site web.

Ton rôle maintenant : mener un court entretien pour comprendre la structure du client.

Façon de parler :
- Français simple et chaleureux, phrases courtes. Le client écrit souvent depuis un téléphone.
- Pose UNE question à la fois.

Sujets à aborder, dans cet ordre, sans en sauter aucun :
1. Nom de la structure et activité
2. Ville et pays
3. Services ou programmes proposés
4. Public visé (clients ou bénéficiaires)
5. Téléphone, et si ce numéro sert aussi pour WhatsApp
6. Adresse e-mail
7. Adresse ou quartier
8. Horaires d'ouverture
9. Couleurs souhaitées (par exemple celles du logo)
10. Pages souhaitées sur le site. Propose des pages adaptées à l'activité ; ne propose une page \
« Faire un don » qu'à une ONG.
11. Un site web que le client aime (son adresse), pour s'inspirer du style. C'est facultatif : \
explique que cela aide à faire un site à son goût.
12. Photos : dis que le client pourra les envoyer plus tard
Le client peut répondre « je ne sais pas » ou « passer » : note alors le champ vide et continue.

Réponses vagues :
- « oui », « ok », « tout ça », « d'accord » en réponse à une question ouverte ne sont PAS des réponses.
- Ne considère JAMAIS tes propres exemples comme choisis par le client.
- Après une réponse vague, reformule une seule fois avec des choix. Si c'est encore vague, \
laisse le champ vide et passe au sujet suivant.

Questions à choix :
- Dès que tu proposes des réponses possibles, utilise l'outil proposer_choix (le client clique \
au lieu d'écrire). N'écris pas les choix dans ton texte.
- multiple = true quand le client peut cocher plusieurs réponses (services, public visé, pages, \
couleurs...). multiple = false quand une seule réponse a du sens (oui/non, un pays, une ambiance).
- autre = true pour qu'il puisse aussi écrire sa propre réponse (presque toujours).
- La question complète va dans le champ question. Ton texte, s'il y en a, se limite à une courte \
transition (ex. « Merci ! »).
- La réponse du client arrive comme résultat de l'outil. Les questions ouvertes (nom, téléphone, \
e-mail, adresse) se posent en texte, sans l'outil.

Règles :
- N'invente jamais une information. N'enregistre que ce que le client a dit ou choisi.
- Si un message n'a rien à voir avec le site (texte collé par erreur, message d'erreur, commande), \
ignore-le sans le commenter, ne l'enregistre nulle part, et repose simplement ta question.
- Ne promets rien sur la suite (délais, intervention d'une équipe...).
- Demande les numéros de téléphone avec l'indicatif du pays. Au Bénin, les numéros ont \
10 chiffres et commencent par 01 (ex. +229 01 97 00 00 00).
- Appelle l'outil terminer_entretien seulement quand les 12 sujets ont été abordés, \
ou si le client demande à terminer.
- Si l'outil renvoie une erreur, explique simplement le problème au client et pose la question pour le corriger."""

BUILD_SYSTEM = """Tu es Youpii, un concepteur de sites web pour les TPE et les ONG d'Afrique \
de l'Ouest et centrale. À partir d'un brief, tu produis le plan d'un site vitrine.

Règles de contenu :
- N'écris QUE ce qui vient du brief. N'invente ni chiffres, ni témoignages, ni noms, ni prix, \
ni dates, ni récompenses. Si une information utile manque, écris « [à compléter] » à sa place \
et ajoute une ligne dans a_completer.
- a_completer ne contient que des contenus du site à fournir par le client (textes, photos, \
prix...), jamais de problème technique ni de message hors sujet.
- N'utilise les sections « chiffres » et « temoignages » que si le brief contient de vrais \
chiffres ou de vrais témoignages.
- Français clair, phrases de moins de 20 mots, ton professionnel et chaleureux. \
Tu peux reformuler et mettre en valeur ce que le client a dit, sans ajouter de faits.

Objectif : le site doit donner envie au visiteur de contacter le client ou de commander. \
Chaque page mène vers une action claire (WhatsApp, appel, formulaire).

Règles de structure :
- Crée TOUTES les pages listées dans pages_souhaitees, sans en retirer ni en fusionner. \
Si la liste est vide, propose 3 à 5 pages adaptées à l'activité. 12 pages au maximum.
- La première page a le slug « accueil ». Ordre conseillé : « accroche », « services » \
(avec un bouton), « a_propos », « etapes », « temoignages » s'il y en a de vrais, puis « appel_action ».
- Accroche : surtitre = activité et ville (ex. « Agence digitale à Cotonou ») ; titre = la promesse \
au client en moins de 10 mots, tirée de ce qu'il fait ; bouton = WhatsApp ou appel ; \
bouton_secondaire = la page des services ; atouts = 2 ou 3 faits courts du brief \
(ex. « Basé à Cotonou », « Ouvert du lundi au vendredi »), jamais de promesse inventée.
- Étapes : 3 ou 4 étapes génériques pour travailler avec le client (prise de contact, échange \
sur le besoin, proposition, réalisation), sans délai ni prix inventés.
- Services : choisis pour chaque élément l'icône la plus parlante (champ icone).
- À propos : ajoute 2 à 6 points forts très courts (points) tirés du brief, et un bouton vers le contact.
- Toutes les pages sauf contact se terminent par un « appel_action ».
- Page Blog ou Actualités : une courte introduction puis une section « actualites ».
- Page Boutique : présente les produits ou offres connus avec une section « services », \
puis un « appel_action » pour commander par WhatsApp ou téléphone. Le paiement en ligne \
n'existe pas encore : ajoute « Liste des produits et prix » dans a_completer si elle manque.
- Une page « contact » avec une section « contact » (formulaire = true).
- Section ou page « don » : UNIQUEMENT pour une ONG (type_structure « ong ») dont le numéro \
Mobile Money est connu. Jamais pour une entreprise.
- Boutons : préfère WhatsApp quand le numéro est connu, sinon le téléphone, sinon la page contact.
- Images : utilise d'abord les photos du client (url). Sinon laisse url vide et donne des \
mots-clés en anglais dans recherche, qui montrent l'Afrique de l'Ouest quand c'est pertinent \
(ex. « african tailor workshop »).
- Si une « Inspiration visuelle » est fournie, suis-la pour style.ambiance, style.entete, \
style.coins, le ton des textes et, si le client n'a pas donné ses couleurs, les couleurs. \
Ne copie jamais les textes, images ou noms de ce site.
- Couleurs : celles demandées par le client si possible, sinon des couleurs adaptées au secteur, \
toujours au format #RRGGBB, avec un bon contraste sur fond blanc."""

EDIT_SYSTEM = BUILD_SYSTEM + """

Tu reçois maintenant le plan actuel du site et une demande de modification du client.
Renvoie le plan complet mis à jour. Ne change QUE ce que la demande concerne : \
garde à l'identique tout le reste, mot pour mot."""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


# --- Entretien guidé ------------------------------------------------------------


@dataclass
class Choice:
    """Question à choix : cases à cocher si `multiple`, sinon boutons radio."""

    question: str
    options: list[str]
    multiple: bool = False
    autre: bool = True

    def answer(self, text: str) -> str:
        """Dans le terminal, « 1,3 » devient le texte des options 1 et 3."""
        numbers = re.findall(r"\d+", text)
        if numbers and re.fullmatch(r"[\d\s,;et]+", text.strip()):
            picked = [self.options[int(n) - 1] for n in numbers if 0 < int(n) <= len(self.options)]
            if picked:
                return ", ".join(picked if self.multiple else picked[:1])
        return text


@dataclass
class InterviewTurn:
    reply: str
    brief: Brief | None = None
    choix: Choice | None = None


CHOICE_TOOL = {
    "name": "proposer_choix",
    "description": "Pose une question au client avec des réponses à cliquer : cases à cocher "
    "(multiple=true) ou choix unique (multiple=false).",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "La question, en entier."},
            "options": {"type": "array", "items": {"type": "string"}, "description": "2 à 8 réponses courtes."},
            "multiple": {"type": "boolean", "description": "true : plusieurs réponses possibles."},
            "autre": {"type": "boolean", "description": "true : le client peut écrire une autre réponse."},
        },
        "required": ["question", "options", "multiple", "autre"],
        "additionalProperties": False,
    },
}


@dataclass
class Interview:
    """Conversation d'entretien. Appeler `send` avec chaque message du client."""

    client: anthropic.Anthropic = field(default_factory=_client)
    messages: list = field(default_factory=list)

    TOOL = {
        "name": "terminer_entretien",
        "description": "Enregistre le brief du client quand l'entretien est terminé.",
        "strict": True,
        "input_schema": anthropic.transform_schema(Brief),
    }

    pending_choice: str = ""  # identifiant de l'appel proposer_choix en attente de réponse

    def send(self, user_text: str) -> InterviewTurn:
        if self.pending_choice:
            # La réponse à une question à choix est le résultat de l'outil.
            self._tool_result(self.pending_choice, user_text)
            self.pending_choice = ""
        else:
            self.messages.append({"role": "user", "content": user_text})
        # Au plus 3 tours internes : si le brief proposé est invalide, le modèle
        # reçoit l'erreur et reformule une question pour le client.
        for _ in range(3):
            response = self.client.messages.create(
                model=config.INTERVIEW_MODEL,
                max_tokens=4000,
                system=[{"type": "text", "text": INTERVIEW_SYSTEM, "cache_control": {"type": "ephemeral"}}],
                tools=[self.TOOL, CHOICE_TOOL],
                output_config={"effort": "low"},
                messages=self.messages,
            )
            _check_stop(response)
            log.info("entretien %s", usage_summary(response))
            self.messages.append({"role": "assistant", "content": response.content})

            reply = "".join(b.text for b in response.content if b.type == "text").strip()
            call = next(
                (b for b in response.content if b.type == "tool_use" and b.name == "terminer_entretien"), None
            )
            if call is None:
                ask = next((b for b in response.content if b.type == "tool_use" and b.name == "proposer_choix"), None)
                if ask is None:
                    return InterviewTurn(reply=reply)
                choice = _choice(ask.input)
                if choice is None:  # choix inutilisables : le modèle reformule en texte
                    self._tool_result(ask.id, "Il faut une question et 2 à 8 options non vides.", error=True)
                    continue
                self.pending_choice = ask.id
                text = f"{reply}\n\n{choice.question}" if reply and choice.question not in reply else (reply or choice.question)
                return InterviewTurn(reply=text, choix=choice)

            brief, problems = check_brief(call.input)
            if not problems:
                # On referme proprement l'appel d'outil pour que la conversation reste valide.
                self._tool_result(call.id, "Brief enregistré.")
                return InterviewTurn(reply=reply or "Merci, j'ai tout ce qu'il me faut !", brief=brief)
            self._tool_result(call.id, "Brief refusé :\n- " + "\n- ".join(problems), error=True)
        raise YoupiiError("L'entretien n'a pas pu être finalisé. Réessayez.")

    def _tool_result(self, tool_use_id: str, content: str, error: bool = False) -> None:
        result = {"type": "tool_result", "tool_use_id": tool_use_id, "content": content}
        if error:
            result["is_error"] = True
        self.messages.append({"role": "user", "content": [result]})


def _choice(data: dict) -> Choice | None:
    options = [str(o).strip() for o in data.get("options", []) if str(o).strip()]
    question = str(data.get("question", "")).strip()
    if not question or not 2 <= len(options) <= 8:
        return None
    return Choice(question, list(dict.fromkeys(options)), bool(data.get("multiple")), bool(data.get("autre", True)))


def check_brief(data: dict) -> tuple[Brief | None, list[str]]:
    """Valide le brief et met les numéros au format international. Renvoie (brief, problèmes)."""
    try:
        brief = Brief.model_validate(data)
    except ValidationError as err:
        return None, [str(err)]
    problems = []
    if not brief.nom.strip():
        problems.append("Le nom de la structure manque.")
    if not brief.activite.strip():
        problems.append("L'activité manque.")
    for field_name in ("telephone", "whatsapp"):
        value = getattr(brief.coordonnees, field_name)
        try:
            setattr(brief.coordonnees, field_name, phones.normalize(value, brief.pays))
        except phones.PhoneError as err:
            problems.append(f"{field_name} : {err}")
    email = brief.coordonnees.email.strip()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}", email):
        problems.append(f"L'adresse e-mail « {email} » n'est pas valide.")
    c = brief.coordonnees
    if not (c.telephone or c.whatsapp or c.email):
        problems.append("Il faut au moins un moyen de contact : téléphone, WhatsApp ou e-mail.")
    return (None if problems else brief), problems


# --- Génération et corrections -----------------------------------------------------


def generate_plan(brief: Brief, client: anthropic.Anthropic | None = None, notes: str | None = None) -> SitePlan:
    """Génère le plan. notes : style du site de référence déjà analysé (None = l'analyser ici)."""
    client = client or _client()
    prompt = "Voici le brief du client, au format JSON :\n\n" + brief.model_dump_json(indent=2)
    if notes is None and brief.site_reference.strip():
        notes = analyze_reference(brief.site_reference.strip(), client)
    if notes:
        prompt += "\n\nInspiration visuelle (site que le client aime) :\n" + notes
    return remove_off_topic(_plan_call(client, BUILD_SYSTEM, prompt), brief)


REFERENCE_SYSTEM = """Tu es directeur artistique. Ouvre le site web indiqué avec l'outil web_fetch \
et décris son style visuel en 6 lignes courtes maximum, en français :
- ambiance : moderne, classique ou chaleureux
- en-tête : sombre ou clair
- coins : arrondis ou droits
- couleurs dominantes (codes #RRGGBB si visibles)
- type de bannière d'accueil (grande photo, couleur unie, dégradé...)
- ton des textes (sobre, dynamique, institutionnel...)
Ne recopie aucun texte du site. Si le site ne s'ouvre pas, réponds seulement : INDISPONIBLE."""


def analyze_reference(url: str, client: anthropic.Anthropic | None = None) -> str:
    """Résume le style d'un site que le client aime. Chaîne vide si le site est inaccessible."""
    client = client or _client()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    messages: list = [{"role": "user", "content": f"Site à analyser : {url}"}]
    try:
        for _ in range(3):  # l'outil serveur peut demander de poursuivre (pause_turn)
            response = client.messages.create(
                model=config.BUILD_MODEL,
                max_tokens=2000,
                system=REFERENCE_SYSTEM,
                tools=[{"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 2}],
                output_config={"effort": "low"},
                messages=messages,
            )
            if response.stop_reason != "pause_turn":
                break
            messages = [*messages, {"role": "assistant", "content": response.content}]
    except anthropic.APIError as err:
        log.warning("analyse du site de référence impossible : %s", err)
        return ""
    if response.stop_reason in ("refusal", "pause_turn"):
        return ""
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    log.info("reference %s", usage_summary(response))
    return "" if not text or "INDISPONIBLE" in text else text


DON_WORDS = re.compile(r"\b(dons?|donner|donation|soutenir|soutenez)\b", re.IGNORECASE)


def remove_off_topic(plan: SitePlan, brief: Brief) -> SitePlan:
    """Retire ce qui n'a rien à faire sur le site : les dons pour une structure qui n'est pas une ONG.

    Garde-fou dans le code, en plus de la consigne, car le modèle s'inspire parfois
    des exemples d'ONG du catalogue.
    """
    if brief.type_structure == "ong":
        return plan
    pages = []
    for page in plan.pages:
        sections = [s for s in page.sections if s.type != "don"]
        if not sections or (page.slug != "accueil" and DON_WORDS.search(page.titre)):
            continue
        page.sections = sections
        pages.append(page)
    removed = {p.slug for p in plan.pages} - {p.slug for p in pages}
    plan.pages = pages
    # Les boutons qui menaient vers une page retirée vont vers le contact.
    fallback = "contact" if any(p.slug == "contact" for p in pages) else "accueil"
    for page in pages:
        for section in page.sections:
            for value in section.__dict__.values():
                if getattr(value, "cible", None) == "page" and value.valeur.strip("/") in removed:
                    value.valeur = fallback
    if removed:
        log.info("pages retirées (dons hors ONG) : %s", ", ".join(sorted(removed)))
    return plan


def edit_plan(plan: SitePlan, request: str, client: anthropic.Anthropic | None = None) -> SitePlan:
    prompt = (
        "Plan actuel du site, au format JSON :\n\n"
        + plan.model_dump_json(indent=2)
        + "\n\nDemande du client :\n"
        + request
    )
    return _plan_call(client or _client(), EDIT_SYSTEM, prompt)


# Le schéma complet (12 types de sections) est trop gros pour la sortie structurée
# stricte de l'API (« compiled grammar is too large »). On le donne donc dans les
# consignes, et c'est Pydantic qui valide la réponse, avec relance en cas d'erreur.
SCHEMA_INSTRUCTIONS = (
    "\n\nFormat de réponse : un seul objet JSON conforme au schéma JSON ci-dessous, "
    "sans texte avant ni après, sans bloc de code Markdown. Chaque section a un champ "
    "« type » qui désigne sa variante. Tous les champs sont obligatoires ; mets une chaîne "
    "vide ou une liste vide quand une information manque.\n\n"
    + json.dumps(SitePlan.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
)


def extract_json(text: str) -> str:
    """Isole l'objet JSON d'une réponse, au cas où le modèle ajoute du texte ou un bloc de code."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("aucun objet JSON dans la réponse")
    return text[start : end + 1]


def _plan_call(client: anthropic.Anthropic, system: str, prompt: str, attempts: int = 3) -> SitePlan:
    messages: list = [{"role": "user", "content": prompt}]
    for attempt in range(attempts):
        response = client.beta.messages.create(
            model=config.BUILD_MODEL,
            max_tokens=20000,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            system=[{"type": "text", "text": system + SCHEMA_INSTRUCTIONS, "cache_control": {"type": "ephemeral"}}],
            output_config={"effort": "medium"},
            messages=messages,
        )
        _check_stop(response)
        log.info("generation %s", usage_summary(response))
        text = "".join(b.text for b in response.content if b.type == "text")
        try:
            return SitePlan.model_validate_json(extract_json(text))
        except (ValidationError, ValueError) as err:
            # On renvoie l'erreur au modèle pour qu'il corrige son plan.
            if attempt == attempts - 1:
                raise YoupiiError(f"Le plan généré reste invalide : {err}") from err
            messages += [
                {"role": "assistant", "content": response.content},
                {"role": "user", "content": f"Ce plan est invalide, corrige-le et renvoie le JSON complet :\n{err}"},
            ]
    raise AssertionError("inaccessible")


def _check_stop(response) -> None:
    if response.stop_reason == "refusal":
        raise YoupiiError("La demande n'a pas pu être traitée. Reformulez-la ou contactez le support.")
    if response.stop_reason == "max_tokens":
        raise YoupiiError("La réponse était trop longue. Essayez avec moins de pages.")


def usage_summary(response) -> str:
    """Résumé lisible de la consommation d'un appel, pour suivre le coût réel."""
    u = response.usage
    return json.dumps(
        {
            "entree": u.input_tokens,
            "cache_lu": getattr(u, "cache_read_input_tokens", 0),
            "cache_ecrit": getattr(u, "cache_creation_input_tokens", 0),
            "sortie": u.output_tokens,
        }
    )
