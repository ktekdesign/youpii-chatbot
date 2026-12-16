"""Les appels à l'API Claude : entretien guidé, génération du plan, corrections.

- L'entretien utilise Claude Haiku 5.5 : conversation courte, coût très faible.
- La génération et les corrections utilisent Claude Sonnet 5.5, avec une sortie
  structurée qui force le respect du schéma SitePlan.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import anthropic
from pydantic import ValidationError

from . import config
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
- Parle en français simple et chaleureux, phrases courtes. Le client écrit souvent depuis un téléphone.
- Pose UNE question à la fois. 5 à 10 questions au total, pas plus.
- Dans l'ordre : nom et activité, ville, services ou programmes, public visé, coordonnées \
(téléphone, WhatsApp, e-mail, adresse), horaires, couleurs souhaitées, pages souhaitées, photos.
- Si le client ne sait pas ou ne veut pas répondre, passe à la suite sans insister.
- N'invente jamais une information. Ce qui n'a pas été dit reste vide.
- Les numéros béninois s'écrivent avec l'indicatif +229 ; garde les autres indicatifs tels quels.
- Dès que tu as l'essentiel (au minimum le nom, l'activité et un moyen de contact), \
appelle l'outil terminer_entretien avec tout ce que tu as appris."""

BUILD_SYSTEM = """Tu es Youpii, un concepteur de sites web pour les TPE et les ONG d'Afrique \
de l'Ouest et centrale. À partir d'un brief, tu produis le plan d'un site vitrine.

Règles de contenu :
- N'écris QUE ce qui vient du brief. N'invente ni chiffres, ni témoignages, ni noms, ni prix, \
ni dates, ni récompenses. Si une information utile manque, écris « [à compléter] » à sa place \
et ajoute une ligne dans a_completer.
- N'utilise les sections « chiffres » et « temoignages » que si le brief contient de vrais \
chiffres ou de vrais témoignages.
- Français clair, phrases de moins de 20 mots, ton professionnel et chaleureux. \
Tu peux reformuler et mettre en valeur ce que le client a dit, sans ajouter de faits.

Règles de structure :
- 3 à 5 pages. La première a le slug « accueil » et commence par une section « accroche ».
- Une page « contact » avec une section « contact ».
- Pour une ONG : une page ou une section « don » seulement si un numéro Mobile Money est connu.
- Boutons : préfère WhatsApp quand le numéro est connu, sinon le téléphone, sinon la page contact.
- Images : utilise d'abord les photos du client (url). Sinon laisse url vide et donne des \
mots-clés en anglais dans recherche, qui montrent l'Afrique de l'Ouest quand c'est pertinent \
(ex. « african tailor workshop »).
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
class InterviewTurn:
    reply: str
    brief: Brief | None = None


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

    def send(self, user_text: str) -> InterviewTurn:
        self.messages.append({"role": "user", "content": user_text})
        response = self.client.messages.create(
            model=config.INTERVIEW_MODEL,
            max_tokens=4000,
            system=[{"type": "text", "text": INTERVIEW_SYSTEM, "cache_control": {"type": "ephemeral"}}],
            tools=[self.TOOL],
            output_config={"effort": "low"},
            messages=self.messages,
        )
        _check_stop(response)
        log.info("entretien %s", usage_summary(response))
        self.messages.append({"role": "assistant", "content": response.content})

        reply = "".join(b.text for b in response.content if b.type == "text").strip()
        for block in response.content:
            if block.type == "tool_use" and block.name == "terminer_entretien":
                brief = Brief.model_validate(block.input)
                # On referme proprement l'appel d'outil pour que la conversation reste valide.
                self.messages.append(
                    {
                        "role": "user",
                        "content": [{"type": "tool_result", "tool_use_id": block.id, "content": "Brief enregistré."}],
                    }
                )
                return InterviewTurn(reply=reply or "Merci, j'ai tout ce qu'il me faut !", brief=brief)
        return InterviewTurn(reply=reply)


# --- Génération et corrections -----------------------------------------------------


def generate_plan(brief: Brief, client: anthropic.Anthropic | None = None) -> SitePlan:
    prompt = "Voici le brief du client, au format JSON :\n\n" + brief.model_dump_json(indent=2)
    return _plan_call(client or _client(), BUILD_SYSTEM, prompt)


def edit_plan(plan: SitePlan, request: str, client: anthropic.Anthropic | None = None) -> SitePlan:
    prompt = (
        "Plan actuel du site, au format JSON :\n\n"
        + plan.model_dump_json(indent=2)
        + "\n\nDemande du client :\n"
        + request
    )
    return _plan_call(client or _client(), EDIT_SYSTEM, prompt)


def _plan_call(client: anthropic.Anthropic, system: str, prompt: str, attempts: int = 2) -> SitePlan:
    messages: list = [{"role": "user", "content": prompt}]
    for attempt in range(attempts):
        response = client.beta.messages.create(
            model=config.BUILD_MODEL,
            max_tokens=16000,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": anthropic.transform_schema(SitePlan)},
            },
            messages=messages,
        )
        _check_stop(response)
        log.info("generation %s", usage_summary(response))
        text = next(b.text for b in response.content if b.type == "text")
        try:
            return SitePlan.model_validate_json(text)
        except ValidationError as err:
            # Le schéma est respecté, mais une règle métier ne l'est pas (slug, couleur...).
            # On renvoie l'erreur au modèle une fois pour qu'il corrige.
            if attempt == attempts - 1:
                raise YoupiiError(f"Le plan généré reste invalide : {err}") from err
            messages += [
                {"role": "assistant", "content": response.content},
                {"role": "user", "content": f"Ce plan ne respecte pas ces règles, corrige-le :\n{err}"},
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
