"""Construction du registre Principal depuis ISPConfig (hors chemin SSH).

Pont d'autorité (key-id n'est pas un champ natif ISPConfig) :
- YOUPII_SSH_KEY_ID dans /etc/youpii.env (root-only) = identifiant opaque
  passé par authorized_keys command=… --key-id …
- Sites / Unix : API déjà utilisée par provision.py — sites_web_domain_get
  (primary_id=-1 = liste, convention remote API ISPConfig 3.x pour la même
  méthode ; pas d'endpoint inventé).
- tenant_id du Principal d'automatisation = le key-id (une clé SSH Youpi
  couvre tous les sites qu'elle provisionne).
- allowed_sites = domain_id ISPConfig (chaîne) ; unix_map = domain_id → system_user.
  resolve_site() ne consomme PAS encore unix_map (fail-closed volontaire).

Ne jamais inventer de mapping. Refuser d'écrire un registre vide.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable

from . import coffre
from .provision import ISPConfig, ProvisionError

ENV_FILE = Path("/etc/youpii.env")
OUTPUT = Path("/etc/youpii/principals.json")
TMP = Path("/etc/youpii/principals.json.tmp")
HOST_SECRETS_DIR = "/run/youpii/secrets"

KEY_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
SITE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
UNIX_USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


class SyncError(RuntimeError):
    """Échec de synchronisation (fail-closed)."""


def load_env_file(path: Path = ENV_FILE) -> dict[str, str]:
    """Parse minimal KEY=VALUE de /etc/youpii.env (pas de shell)."""
    if not path.is_file():
        raise SyncError(f"missing env file: {path}")
    env: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        env[key] = value
    return env


def _merge_runtime_env(file_env: dict[str, str]) -> dict[str, str]:
    """Fichier env + secrets coffre (hôte : /run/youpii/secrets).

    Une valeur vide pour une clé YOUPII_* dans le fichier compte comme absente :
    os.environ / coffre peuvent alors la remplir (ex. YOUPII_ISPC_USER= dans
    /etc/youpii.env ne doit pas masquer le secret ouvert sous /run/youpii/secrets).
    """
    # Sur l'hôte les secrets ouverts sont sous /run/youpii/secrets (pas /run/secrets).
    if not os.environ.get("YOUPII_SECRETS_DIR") and Path(HOST_SECRETS_DIR).is_dir():
        os.environ["YOUPII_SECRETS_DIR"] = HOST_SECRETS_DIR
    merged: dict[str, str] = {}
    for key, value in file_env.items():
        if key.startswith("YOUPII_") and value == "":
            continue
        merged[key] = value
    for key, value in os.environ.items():
        if key.startswith("YOUPII_") and value != "":
            merged[key] = value
    for name, value in coffre.tous().items():
        if value:
            merged[name] = value
    return merged


def fetch_web_domains(ispc: ISPConfig) -> list[dict[str, Any]]:
    """Liste les sites web via sites_web_domain_get (même méthode que provision.py).

    primary_id=-1 : convention documentée de l'API distante ISPConfig 3.x pour
    renvoyer tous les enregistrements de cette ressource (pas un autre endpoint).
    """
    result = ispc.call("sites_web_domain_get", primary_id=-1)
    if result is None:
        return []
    if isinstance(result, dict):
        # Certaines versions renvoient un seul dict si un seul site.
        return [result]
    if isinstance(result, list):
        return [row for row in result if isinstance(row, dict)]
    raise SyncError(f"unexpected sites_web_domain_get shape: {type(result).__name__}")


def build_registry_from_domains(
    key_id: str,
    domains: list[dict[str, Any]],
    *,
    ssh_key_fp: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Construit {key_id: {tenant_id, allowed_sites, unix_map, ssh_key_fp?}}."""
    if not KEY_ID_RE.fullmatch(key_id):
        raise SyncError("invalid YOUPII_SSH_KEY_ID")

    allowed_sites: list[str] = []
    unix_map: dict[str, str] = {}

    for row in domains:
        # Uniquement les vhosts actifs (pas alias / sous-domaines inactifs).
        if str(row.get("type", "vhost")).lower() not in ("vhost", ""):
            continue
        active = str(row.get("active", "y")).lower()
        if active in ("n", "no", "false", "0"):
            continue
        try:
            domain_id = int(row["domain_id"])
        except (KeyError, TypeError, ValueError) as err:
            raise SyncError("web_domain row missing domain_id") from err
        site_id = str(domain_id)
        if not SITE_ID_RE.fullmatch(site_id):
            raise SyncError(f"domain_id not usable as site_id: {site_id!r}")
        system_user = row.get("system_user")
        if not isinstance(system_user, str) or not UNIX_USER_RE.fullmatch(system_user):
            raise SyncError(f"invalid system_user for domain_id={site_id}")
        if site_id in unix_map:
            raise SyncError(f"duplicate domain_id in ISPConfig response: {site_id}")
        allowed_sites.append(site_id)
        unix_map[site_id] = system_user

    if not allowed_sites:
        raise SyncError("ISPConfig returned no usable web domains — refusing empty registry")

    allowed_sites.sort(key=lambda s: int(s))
    entry: dict[str, Any] = {
        # Une clé d'automatisation Youpi : tenant = key-id (pas un client ISPConfig).
        "tenant_id": key_id,
        "allowed_sites": allowed_sites,
        # Présent pour un futur resolve_site ; NON consommé tant que fail-closed.
        "unix_map": {sid: unix_map[sid] for sid in allowed_sites},
    }
    fp = (ssh_key_fp or key_id).strip()
    if not re.fullmatch(r"[A-Za-z0-9:_-]+={0,2}", fp):
        raise SyncError("invalid YOUPII_SSH_KEY_FP / key-id for ssh_key_fp")
    entry["ssh_key_fp"] = fp
    return {key_id: entry}


def build_registry(
    env: dict[str, str],
    *,
    ispc_factory: Callable[..., ISPConfig] | None = None,
) -> dict[str, dict[str, Any]]:
    """Interroge ISPConfig une fois et construit le registre."""
    key_id = (env.get("YOUPII_SSH_KEY_ID") or "").strip()
    if not key_id:
        raise SyncError(
            "YOUPII_SSH_KEY_ID missing in /etc/youpii.env — "
            "key-id is not an ISPConfig field; set the opaque id used in authorized_keys --key-id"
        )

    url = (env.get("YOUPII_ISPC_URL") or "").strip()
    user = (env.get("YOUPII_ISPC_USER") or "").strip()
    password = (env.get("YOUPII_ISPC_PASSWORD") or "").strip()
    if not url or not user or not password:
        raise SyncError("YOUPII_ISPC_URL / USER / PASSWORD missing — cannot query ISPConfig")

    verify = env.get("YOUPII_ISPC_VERIFY_TLS", "1") not in ("0", "non", "false")
    factory = ispc_factory or ISPConfig
    ispc = factory(url, user, password, verify=verify)
    try:
        domains = fetch_web_domains(ispc)
    except ProvisionError as err:
        raise SyncError(str(err)) from err
    finally:
        try:
            ispc.logout()
        except Exception:
            pass

    if not domains:
        raise SyncError("ISPConfig source empty (no web domains) — refusing to write")

    return build_registry_from_domains(
        key_id,
        domains,
        ssh_key_fp=(env.get("YOUPII_SSH_KEY_FP") or "").strip() or None,
    )


def write_registry(registry: dict[str, dict[str, Any]], output: Path = OUTPUT, tmp: Path = TMP) -> None:
    if not registry:
        raise SyncError("refusing to write empty registry")
    output.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(output.parent, 0o700)
    payload = json.dumps(registry, indent=2, sort_keys=True).encode("utf-8")
    tmp.write_bytes(payload)
    os.chmod(tmp, 0o600)
    os.rename(tmp, output)
    os.chmod(output, 0o600)


def main(argv: list[str] | None = None) -> int:
    _ = argv  # CLI sans options pour l'instant
    if os.geteuid() != 0:
        print("youpii-sync-principals: must be run as root", file=sys.stderr)
        return 1
    try:
        file_env = load_env_file(ENV_FILE)
        env = _merge_runtime_env(file_env)
        registry = build_registry(env)
        write_registry(registry)
    except SyncError as err:
        print(f"youpii-sync-principals: {err}", file=sys.stderr)
        return 1
    print(f"wrote {OUTPUT} ({len(registry)} entries)")
    return 0
