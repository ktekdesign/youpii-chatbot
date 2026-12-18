"""Paiement de l'offre Pro par FedaPay (Mobile Money et carte).

Règles de sécurité :
- Youpi crée lui-même chaque transaction et la note dans paiements.json (chmod 600).
- Un paiement n'est appliqué qu'après relecture de la transaction auprès de l'API FedaPay
  (jamais sur la foi du navigateur ni du seul contenu du webhook), si elle est connue, payée,
  et du bon montant. Il n'est appliqué qu'une fois.
- Le webhook est signé (en-tête X-FEDAPAY-SIGNATURE : « t=<horodatage>,s=<HMAC-SHA256 de
  "t.corps"> », comme la bibliothèque officielle), avec une tolérance de 5 minutes.
- Aucun numéro de téléphone ni nom n'est envoyé à FedaPay par Youpi : le client les saisit
  sur la page de paiement de FedaPay. Seule l'adresse e-mail vérifiée du compte est transmise.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import logging
import os
import threading
import time
from pathlib import Path

import httpx

from . import coffre, config

log = logging.getLogger(__name__)

PAYE = ("approved", "transferred")  # statuts FedaPay d'un paiement encaissé
_lock = threading.Lock()
_apply_lock = threading.Lock()


class PaiementErreur(RuntimeError):
    pass


def actif() -> bool:
    """Paiement en ligne possible (clé secrète FedaPay réglée et prix connu) ?"""
    return bool(coffre.lire("YOUPII_FEDAPAY_SECRET_KEY")) and montant() > 0


def montant() -> int:
    return int(config.PRO_PRIX_VALEUR)


def api_url() -> str:
    if config.FEDAPAY_API_URL:
        return config.FEDAPAY_API_URL.rstrip("/")
    return "https://api.fedapay.com/v1" if config.FEDAPAY_ENV == "live" else "https://sandbox-api.fedapay.com/v1"


def _path() -> Path:
    custom = os.environ.get("YOUPII_PAIEMENTS_FICHIER")
    return Path(custom) if custom else Path(config.VERSIONS_DIR).resolve().parent / "paiements.json"


def _load() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def lire(transaction_id: int | str) -> dict | None:
    return _load().get(str(transaction_id))


def _objet(data: dict, nom: str) -> dict:
    """Réponses FedaPay : {"v1/transaction": {...}} (API actuelle) ou l'objet seul."""
    for key in (f"v1/{nom}", nom):
        if isinstance(data.get(key), dict):
            return data[key]
    return data


class FedaPay:
    def __init__(self, secret: str = "", base: str = "", client: httpx.Client | None = None):
        self.secret = secret or coffre.lire("YOUPII_FEDAPAY_SECRET_KEY")
        self.base = base or api_url()
        self.client = client or httpx.Client(timeout=30)

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            r = self.client.request(method, self.base + path, json=body,
                                    headers={"Authorization": f"Bearer {self.secret}", "Accept": "application/json"})
        except httpx.HTTPError as err:
            raise PaiementErreur(f"FedaPay injoignable : {type(err).__name__}") from err
        if r.status_code >= 400:
            raise PaiementErreur(f"FedaPay {method} {path} : HTTP {r.status_code}")
        try:
            return r.json()
        except ValueError as err:
            raise PaiementErreur("réponse FedaPay illisible") from err

    def create(self, description: str, amount: int, callback_url: str, email: str, metadata: dict) -> dict:
        body = {"description": description, "amount": amount, "currency": {"iso": config.FEDAPAY_DEVISE},
                "callback_url": callback_url, "custom_metadata": metadata}
        if email:
            body["customer"] = {"email": email}
        return _objet(self._call("POST", "/transactions", body), "transaction")

    def token(self, transaction_id: int) -> dict:
        return self._call("POST", f"/transactions/{int(transaction_id)}/token")

    def get(self, transaction_id: int) -> dict:
        return _objet(self._call("GET", f"/transactions/{int(transaction_id)}"), "transaction")


def creer(site_id: str, email: str, retour_url: str, fedapay: FedaPay | None = None,
          domaine: str = "", domaine_type: str = "") -> dict:
    """Crée la transaction de l'offre Pro pour ce site et renvoie {"id", "url"} (page de paiement)."""
    fp = fedapay or FedaPay()
    amount = montant()
    label = f" - {domaine}" if domaine else ""
    tx = fp.create(f"Youpi - offre Pro {config.PRO_MOIS} mois - {site_id}{label}", amount, retour_url, email,
                   {"site": site_id, "formule": "pro", "domaine": domaine, "domaine_type": domaine_type})
    tx_id = tx.get("id")
    if not isinstance(tx_id, int):
        raise PaiementErreur("transaction FedaPay sans identifiant")
    url = str(fp.token(tx_id).get("url") or "")
    if not url.startswith("https://"):
        raise PaiementErreur("lien de paiement FedaPay invalide")
    with _lock:
        data = _load()
        data[str(tx_id)] = {"site": site_id, "compte": email, "montant": amount, "devise": config.FEDAPAY_DEVISE,
                            "domaine": domaine, "domaine_type": domaine_type, "statut": "cree", "cree_le": time.strftime("%Y-%m-%d %H:%M:%S")}
        _save(data)
    return {"id": tx_id, "url": url}


def signature_valide(corps: bytes, entete: str, secret: str, tolerance: int = 300, now: float | None = None) -> bool:
    """Vérifie X-FEDAPAY-SIGNATURE (même schéma que la bibliothèque officielle FedaPay)."""
    if not secret or not entete:
        return False
    stamp, signatures = None, []
    for part in entete.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and value.isdigit():
            stamp = int(value)
        elif key == "s" and value:
            signatures.append(value)
    if stamp is None or not signatures:
        return False
    if tolerance > 0 and abs((now or time.time()) - stamp) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{stamp}.".encode() + corps, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in signatures)


def transaction_du_webhook(corps: bytes) -> int | None:
    """Identifiant de transaction d'un événement FedaPay (le reste est relu auprès de l'API)."""
    try:
        event = json.loads(corps)
    except ValueError:
        return None
    if not isinstance(event, dict) or not str(event.get("name", "")).startswith("transaction."):
        return None
    entity = event.get("entity") or event.get("object") or {}
    if isinstance(entity, dict):
        entity = _objet(entity, "transaction")
        if isinstance(entity.get("id"), int):
            return entity["id"]
    return None


def verifier(transaction_id: int, appliquer, fedapay: FedaPay | None = None) -> str:
    """Relit la transaction chez FedaPay ; si elle est payée, appelle appliquer(site, compte, tx_id)
    une seule fois. Renvoie "paye", "deja", "en_attente", "echec" ou "inconnu"."""
    with _apply_lock:  # webhook et retour du client peuvent arriver en même temps
        known = lire(transaction_id)
        if not known:
            return "inconnu"  # pas créée par Youpi : ignorée
        if known.get("statut") == "applique":
            return "deja"
        tx = (fedapay or FedaPay()).get(transaction_id)
        status = str(tx.get("status", ""))
        meta = tx.get("custom_metadata") or {}
        if status not in PAYE:
            _note(transaction_id, statut=status or "inconnu")
            return "echec" if status in ("declined", "canceled", "refunded") else "en_attente"
        if int(tx.get("amount") or 0) < int(known["montant"]) or (meta and meta.get("site") != known["site"]):
            _note(transaction_id, statut="anomalie")
            raise PaiementErreur(f"transaction {transaction_id} : montant ou site différent de la commande")
        # Appliqué d'abord, noté ensuite : en cas d'erreur, le prochain webhook réessaie.
        appliquer(known["site"], known.get("compte", ""), transaction_id)
        _note(transaction_id, statut="applique", paye_le=datetime.date.today().isoformat())
        return "paye"


def _note(transaction_id: int, **changes) -> None:
    with _lock:
        data = _load()
        if str(transaction_id) in data:
            data[str(transaction_id)].update(changes)
            _save(data)
