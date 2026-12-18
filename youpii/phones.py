"""Vérifie et met en forme les numéros de téléphone donnés pendant l'entretien.

Le Bénin est contrôlé strictement : depuis le 30 novembre 2024, un numéro béninois
a 10 chiffres et commence par 01 (ex. +229 01 97 00 00 00). Pour les autres pays,
on exige l'indicatif international et une longueur plausible (norme E.164).
"""

from __future__ import annotations

import re
import unicodedata

from . import config

BENIN = config.INDICATIF_PAYS  # indicatif par défaut (YOUPII_INDICATIF_PAYS)

# Indicatifs des pays visés en priorité (zone franc CFA), pour reconnaître le pays.
COUNTRY_CODES = {
    "229": "Bénin",
    "225": "Côte d'Ivoire",
    "221": "Sénégal",
    "228": "Togo",
    "226": "Burkina Faso",
    "223": "Mali",
    "227": "Niger",
    "245": "Guinée-Bissau",
    "237": "Cameroun",
    "241": "Gabon",
    "242": "Congo",
    "236": "Centrafrique",
    "235": "Tchad",
    "240": "Guinée équatoriale",
}


class PhoneError(ValueError):
    """Numéro invalide, avec un message à transmettre au client."""


def _is_benin(pays: str) -> bool:
    text = unicodedata.normalize("NFKD", pays).encode("ascii", "ignore").decode().lower()
    return "benin" in text


def _format_benin(digits: str) -> str:
    return "+229 " + " ".join(digits[i : i + 2] for i in range(0, 10, 2))


def normalize(number: str, pays: str) -> str:
    """Renvoie le numéro au format international lisible, ou lève PhoneError."""
    raw = number.strip()
    if not raw:
        return ""
    if re.search(r"[^\d\s+().\-/]", raw):
        raise PhoneError(f"« {raw} » contient des caractères qui ne sont pas des chiffres.")
    international = raw.startswith("+") or raw.startswith("00")
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("00"):
        digits = digits[2:]

    if international:
        if digits.startswith(BENIN):
            return _benin_national(digits[3:], raw)
        if not 8 <= len(digits) <= 15:
            raise PhoneError(f"« {raw} » n'a pas une longueur de numéro international valide.")
        return "+" + digits

    if _is_benin(pays):
        return _benin_national(digits, raw)
    raise PhoneError(
        f"Pour « {raw} », précisez l'indicatif du pays (par exemple +229 pour le Bénin, +225 pour la Côte d'Ivoire)."
    )


def _benin_national(digits: str, raw: str) -> str:
    if len(digits) == 10 and digits.startswith("01"):
        return _format_benin(digits)
    if len(digits) == 8:
        raise PhoneError(
            f"« {raw} » est à l'ancien format béninois à 8 chiffres. "
            f"Depuis novembre 2024, il faut ajouter 01 devant : 01 {digits[:2]} {digits[2:4]} {digits[4:6]} {digits[6:]}."
        )
    raise PhoneError(
        f"« {raw} » ne ressemble pas à un numéro béninois (10 chiffres commençant par 01). "
        "Si ce numéro est d'un autre pays, donnez-le avec son indicatif, par exemple +33 ou +55."
    )
