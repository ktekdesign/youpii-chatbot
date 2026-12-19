"""Construction du registre Principal depuis ISPConfig (hors chemin SSH).

Pont d'autorité (key-id n'est pas un champ natif ISPConfig) :
- Sites / Unix : API déjà utilisée par provision.py — sites_web_domain_get
  (primary_id=-1 = liste, convention remote API ISPConfig 3.x pour la même
  méthode ; pas d'endpoint inventé).
- allowed_sites = domain_id ISPConfig (chaîne) ; unix_map = domain_id → system_user.
  resolve_site() consomme unix_map seulement si gate staging
  /etc/youpii/allow-resolve-site est présent (sinon fail-closed).

Multi-client (Option 2, désignée opérateur) :
- Source réelle : /etc/youpii/keyid-client.map (0600 root) — format key-id:client_id.
- Producteur : provision.py après client_add (upsert atomique).
- Consommateur : ce module uniquement ; main() charge la map, interroge MySQL
  (compte RO localhost/socket) pour domain_id ∈ client via
  web_domain.sys_groupid → sys_group.groupid → sys_group.client_id, puis croise
  les rows API par domain_id (le champ API client_id est ABSENT live).
- Map absente / corrupt / vide, requête DB en échec, ou aucun domain_id →
  SyncError (fail-closed). Pas d'autre map inventée.
- resolve_site / garde_ssh / prod : hors périmètre (décisions séparées).

Refuser d'écrire un registre vide.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from . import coffre
from .keyid_client_map import (
    KEYID_CLIENT_MAP,
    KeyidClientMapError,
    load_keyid_client_map,
)
from .provision import ISPConfig, ProvisionError

ENV_FILE = Path("/etc/youpii.env")
OUTPUT = Path("/etc/youpii/principals.json")
TMP = Path("/etc/youpii/principals.json.tmp")
HOST_SECRETS_DIR = "/run/youpii/secrets"

KEY_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
SITE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
UNIX_USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")

# Jointure VPS prouvée (dbispconfig) — SELECT domain_id pour un client_id > 0
# sur le server_id local (YOUPII_ISPC_SERVER_ID). web_domain.client_id n'existe
# pas ; ownership = sys_group.client_id. Filtre server_id : exclut les vhosts
# d'autres nœuds ISPConfig multi-serveur.
DOMAINS_BY_CLIENT_SQL = (
    "SELECT wd.domain_id "
    "FROM web_domain wd "
    "INNER JOIN sys_group sg ON sg.groupid = wd.sys_groupid "
    "WHERE sg.client_id = {client_id} "
    "AND wd.server_id = {server_id} "
    "AND wd.active = 'y' "
    "AND (wd.type = 'vhost' OR wd.type = '' OR wd.type IS NULL) "
    "ORDER BY wd.domain_id"
)

DomainIdsForClient = Callable[[int], set[int]]
UnixUserExists = Callable[[str], bool]


def unix_user_exists(username: str) -> bool:
    """True si le compte Unix local existe (pwd.getpwnam). Fail-closed sinon."""
    try:
        import pwd
    except ImportError as err:
        raise SyncError(
            "pwd module unavailable — cannot verify system_user (fail-closed)"
        ) from err
    try:
        pwd.getpwnam(username)
        return True
    except KeyError:
        return False


def resolve_ispc_server_id(env: dict[str, str]) -> int:
    """YOUPII_ISPC_SERVER_ID (défaut 1) — entier > 0, aligné provision.py."""
    raw = (env.get("YOUPII_ISPC_SERVER_ID") or "1").strip() or "1"
    try:
        server_id = int(raw)
    except ValueError as err:
        raise SyncError(f"invalid YOUPII_ISPC_SERVER_ID: {raw!r}") from err
    if server_id <= 0:
        raise SyncError(f"invalid YOUPII_ISPC_SERVER_ID: {server_id}")
    return server_id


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

    ``YOUPII_PRINCIPALS_DB_PASSWORD`` est dans ``coffre.SECRETS`` / youpi-secret
    LISTE : lu depuis le coffre ouvert (re-seed boot via systemd-creds). Un
    fichier coffre présent mais illisible (droits) → SyncError fail-closed.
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
    try:
        for name, value in coffre.tous().items():
            if value:
                merged[name] = value
    except RuntimeError as err:
        raise SyncError(f"coffre unreadable — refusing sync (fail-closed): {err}") from err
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


def require_keyid_client_map(keyid_to_client: dict[str, int] | None) -> dict[str, int]:
    """Exige une map key-id → ISPConfig client_id (fail-closed si absente).

    L'appelant fournit un dict déjà lu (load_keyid_client_map) ou une fixture
    de test. La source production désignée est /etc/youpii/keyid-client.map.
    """
    if not keyid_to_client:
        raise SyncError(
            "key-id→ISPConfig client_id map missing — "
            "refusing multi-client registry (fail-closed)"
        )
    cleaned: dict[str, int] = {}
    for raw_key, raw_cid in keyid_to_client.items():
        key_id = str(raw_key).strip()
        if not KEY_ID_RE.fullmatch(key_id):
            raise SyncError(f"invalid key-id in client map: {key_id!r}")
        try:
            client_id = int(raw_cid)
        except (TypeError, ValueError) as err:
            raise SyncError(f"invalid ISPConfig client_id for key-id {key_id!r}") from err
        if client_id <= 0:
            raise SyncError(f"invalid ISPConfig client_id for key-id {key_id!r}")
        if key_id in cleaned:
            raise SyncError(f"duplicate key-id in client map: {key_id}")
        cleaned[key_id] = client_id
    if not cleaned:
        raise SyncError(
            "key-id→ISPConfig client_id map missing — "
            "refusing multi-client registry (fail-closed)"
        )
    return cleaned


def filter_domains_by_domain_ids(
    domains: list[dict[str, Any]],
    allowed_domain_ids: set[int],
) -> list[dict[str, Any]]:
    """Retient les rows API dont ``domain_id`` est dans l'ensemble MySQL autorisé.

    L'ensemble vient de ``mysql_fetch_domain_ids_for_client`` (jointure
    sys_group), pas du champ API ``client_id`` (absent live).
    """
    if not allowed_domain_ids:
        return []
    matched: list[dict[str, Any]] = []
    for row in domains:
        try:
            domain_id = int(row["domain_id"])
        except (KeyError, TypeError, ValueError) as err:
            raise SyncError("web_domain row missing domain_id") from err
        if domain_id in allowed_domain_ids:
            matched.append(row)
    return matched


def mysql_fetch_domain_ids_for_client(client_id: int, env: dict[str, str]) -> set[int]:
    """SELECT domain_id pour un client via jointure sys_group (compte RO local).

    Connexion limitée : user/password depuis env/coffre ; host localhost ou
    socket Unix uniquement. Fail-closed si crédentials manquants, mysql absent,
    ou la commande échoue. ``client_id`` doit être un entier > 0 (jamais 0/admin).
    Filtre aussi ``wd.server_id`` (= YOUPII_ISPC_SERVER_ID) pour isoler le nœud local.
    """
    if client_id <= 0:
        raise SyncError("invalid ISPConfig client_id for domain ownership query")
    server_id = resolve_ispc_server_id(env)
    user = (env.get("YOUPII_PRINCIPALS_DB_USER") or "youpii_principals_ro").strip()
    # Mot de passe via merge env/coffre (_merge_runtime_env → coffre.SECRETS /
    # youpi-secret). Absent → fail-closed. Coffre illisible (droits) lève déjà
    # RuntimeError dans coffre.lire / _merge_runtime_env.
    password = (env.get("YOUPII_PRINCIPALS_DB_PASSWORD") or "").strip()
    database = (env.get("YOUPII_PRINCIPALS_DB_NAME") or "dbispconfig").strip()
    socket = (env.get("YOUPII_PRINCIPALS_DB_SOCKET") or "").strip()
    host = (env.get("YOUPII_PRINCIPALS_DB_HOST") or "localhost").strip()
    if not user:
        raise SyncError("YOUPII_PRINCIPALS_DB_USER missing — refusing (fail-closed)")
    if not password:
        raise SyncError(
            "YOUPII_PRINCIPALS_DB_PASSWORD missing — "
            "cannot query domain ownership (fail-closed)"
        )
    if not database:
        raise SyncError("YOUPII_PRINCIPALS_DB_NAME missing — refusing (fail-closed)")
    if socket:
        endpoint_ok = True
    elif host in ("localhost", "127.0.0.1", "::1"):
        endpoint_ok = True
    else:
        endpoint_ok = False
    if not endpoint_ok:
        raise SyncError(
            "principals DB must use localhost or Unix socket only (fail-closed)"
        )

    sql = DOMAINS_BY_CLIENT_SQL.format(
        client_id=int(client_id),
        server_id=int(server_id),
    )
    # defaults-extra-file : mot de passe hors argv /proc.
    cfg_lines = [
        "[client]",
        f"user={user}",
        f"password={password}",
        f"database={database}",
    ]
    if socket:
        cfg_lines.append(f"socket={socket}")
    else:
        cfg_lines.append(f"host={host}")
    cfg_body = "\n".join(cfg_lines) + "\n"
    cfg_path: str | None = None
    try:
        fd, cfg_path = tempfile.mkstemp(prefix=".youpii-principals-my.", suffix=".cnf")
        try:
            os.write(fd, cfg_body.encode("utf-8"))
        finally:
            os.close(fd)
        os.chmod(cfg_path, 0o600)
        cmd = [
            "mysql",
            f"--defaults-extra-file={cfg_path}",
            "--batch",
            "--raw",
            "--skip-column-names",
            "-e",
            sql,
        ]
        try:
            proc = subprocess.run(
                cmd,
                check=False,
                capture_output=True,
                text=True,
                timeout=60,
            )
        except FileNotFoundError as err:
            raise SyncError(
                "mysql client missing — cannot query domain ownership (fail-closed)"
            ) from err
        except subprocess.TimeoutExpired as err:
            raise SyncError(
                f"domain ownership query timed out for client_id={client_id}"
            ) from err
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            hint = detail[-1] if detail else f"exit {proc.returncode}"
            raise SyncError(
                f"domain ownership query failed for client_id={client_id}: {hint}"
            )
        ids: set[int] = set()
        for line in proc.stdout.splitlines():
            raw = line.strip()
            if not raw:
                continue
            try:
                ids.add(int(raw))
            except ValueError as err:
                raise SyncError(
                    f"domain ownership query returned non-integer domain_id: {raw!r}"
                ) from err
        return ids
    finally:
        if cfg_path is not None:
            try:
                os.unlink(cfg_path)
            except OSError:
                pass


def make_domain_ids_query(env: dict[str, str]) -> DomainIdsForClient:
    """Fabrique le callable root-only MySQL pour ``build_isolated_registry``."""

    def query(client_id: int) -> set[int]:
        return mysql_fetch_domain_ids_for_client(client_id, env)

    return query


def build_registry_from_domains(
    key_id: str,
    domains: list[dict[str, Any]],
    *,
    ssh_key_fp: str | None = None,
    unix_user_exists_fn: UnixUserExists | None = None,
) -> dict[str, dict[str, Any]]:
    """Construit {key_id: {tenant_id, allowed_sites, unix_map, ssh_key_fp?}}.

    Chaque ``system_user`` doit exister sur l'hôte (pwd) avant d'entrer dans
    ``unix_map`` — sinon SyncError fail-closed. Les tests injectent
    ``unix_user_exists_fn``.
    """
    if not KEY_ID_RE.fullmatch(key_id):
        raise SyncError("invalid YOUPII_SSH_KEY_ID")

    check_user = unix_user_exists_fn or unix_user_exists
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
        if not check_user(system_user):
            raise SyncError(
                f"system_user does not exist on host for domain_id={site_id}: "
                f"{system_user!r} — refusing (fail-closed)"
            )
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
        # Consommé par resolve_site uniquement si /etc/youpii/allow-resolve-site.
        "unix_map": {sid: unix_map[sid] for sid in allowed_sites},
    }
    fp = (ssh_key_fp or key_id).strip()
    if not re.fullmatch(r"[A-Za-z0-9:_-]+={0,2}", fp):
        raise SyncError("invalid YOUPII_SSH_KEY_FP / key-id for ssh_key_fp")
    entry["ssh_key_fp"] = fp
    return {key_id: entry}


def build_isolated_registry(
    keyid_to_client: dict[str, int] | None,
    domains: list[dict[str, Any]],
    *,
    domain_ids_for_client: DomainIdsForClient,
    ssh_key_fp_by_key: dict[str, str] | None = None,
    unix_user_exists_fn: UnixUserExists | None = None,
) -> dict[str, dict[str, Any]]:
    """Registre multi-clé filtré par ownership MySQL (fail-closed sans map / sans match).

    Pour chaque key-id → client_id (map), interroge les ``domain_id`` appartenant
    à ce client (jointure sys_group), puis croise les rows API ``sites_web_domain_get``.
    """
    mapping = require_keyid_client_map(keyid_to_client)
    fps = ssh_key_fp_by_key or {}
    registry: dict[str, dict[str, Any]] = {}
    for key_id, client_id in mapping.items():
        try:
            allowed_ids = domain_ids_for_client(client_id)
        except SyncError:
            raise
        except Exception as err:
            raise SyncError(
                f"domain ownership query failed for client_id={client_id}"
            ) from err
        if not allowed_ids:
            raise SyncError(
                f"no domains for ISPConfig client_id={client_id} — refusing (fail-closed)"
            )
        filtered = filter_domains_by_domain_ids(domains, allowed_ids)
        entry_reg = build_registry_from_domains(
            key_id,
            filtered,
            ssh_key_fp=(fps.get(key_id) or "").strip() or None,
            unix_user_exists_fn=unix_user_exists_fn,
        )
        registry.update(entry_reg)
    if not registry:
        raise SyncError("refusing to write empty multi-client registry")
    return registry

def _ispc_creds(env: dict[str, str]) -> tuple[str, str, str, bool]:
    url = (env.get("YOUPII_ISPC_URL") or "").strip()
    user = (env.get("YOUPII_ISPC_USER") or "").strip()
    password = (env.get("YOUPII_ISPC_PASSWORD") or "").strip()
    if not url or not user or not password:
        raise SyncError("YOUPII_ISPC_URL / USER / PASSWORD missing — cannot query ISPConfig")
    verify = env.get("YOUPII_ISPC_VERIFY_TLS", "1") not in ("0", "non", "false")
    return url, user, password, verify


def build_registry(
    env: dict[str, str],
    *,
    ispc_factory: Callable[..., ISPConfig] | None = None,
) -> dict[str, dict[str, Any]]:
    """Chemin mono-clé legacy (YOUPII_SSH_KEY_ID → tous les vhosts actifs).

    Conservé pour tests / transition. ``main()`` utilise ``build_registry_isolated``.
    """
    key_id = (env.get("YOUPII_SSH_KEY_ID") or "").strip()
    if not key_id:
        raise SyncError(
            "YOUPII_SSH_KEY_ID missing in /etc/youpii.env — "
            "key-id is not an ISPConfig field; set the opaque id used in authorized_keys --key-id"
        )

    url, user, password, verify = _ispc_creds(env)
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


def build_registry_isolated(
    env: dict[str, str],
    *,
    ispc_factory: Callable[..., ISPConfig] | None = None,
    map_path: Path = KEYID_CLIENT_MAP,
    domain_ids_for_client: DomainIdsForClient | None = None,
) -> dict[str, dict[str, Any]]:
    """Interroge ISPConfig + MySQL et construit un registre multi-clé isolé.

    Source d'autorité key-id→client_id : /etc/youpii/keyid-client.map (Option 2).
    Ownership domain→client : jointure MySQL sys_group (compte RO local).
    Fail-closed si map absente/corrupt/vide, requête DB en échec, ou aucun match.
    """
    try:
        keyid_to_client = load_keyid_client_map(map_path)
    except KeyidClientMapError as err:
        raise SyncError(str(err)) from err

    url, user, password, verify = _ispc_creds(env)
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

    fps: dict[str, str] = {}
    default_fp = (env.get("YOUPII_SSH_KEY_FP") or "").strip()
    if default_fp and len(keyid_to_client) == 1:
        only_key = next(iter(keyid_to_client))
        fps[only_key] = default_fp

    query = domain_ids_for_client or make_domain_ids_query(env)
    return build_isolated_registry(
        keyid_to_client,
        domains,
        domain_ids_for_client=query,
        ssh_key_fp_by_key=fps,
        # Prod : pwd.getpwnam via unix_user_exists (défaut).
        unix_user_exists_fn=None,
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
        registry = build_registry_isolated(env)
        write_registry(registry)
    except SyncError as err:
        print(f"youpii-sync-principals: {err}", file=sys.stderr)
        return 1
    print(f"wrote {OUTPUT} ({len(registry)} entries)")
    return 0
