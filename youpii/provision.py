"""Mise en ligne d'un site client sur notre VPS : ISPConfig 3, Cloudflare, WordPress.

Étapes (chacune peut être relancée sans rien casser) :
1. Cloudflare : sous-domaine <slug>.<YOUPII_DOMAINE> qui pointe vers le VPS (proxy activé).
2. ISPConfig  : client, site web, utilisateur et base de données MySQL (API distante JSON).
3. Serveur    : WordPress installé par SSH avec WP-CLI, thème Youpi activé,
                mot de passe d'application créé pour que Youpi publie les pages.
Ensuite, `WordPressClient.publish` envoie les pages comme pour n'importe quel site.

Réglages : voir `ProvisionConfig.from_env` (variables d'environnement, jamais dans le code).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shlex
import string
import tempfile
import time
import unicodedata
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Protocol

import httpx

from . import coffre, config, wp_commun
from .langues import LOCALES_WP

log = logging.getLogger("youpii.provision")


class ProvisionError(RuntimeError):
    """Erreur de mise en ligne, présentable en français."""


class AddressTaken(ProvisionError):
    """L'adresse demandée appartient déjà à quelqu'un d'autre : le client doit en choisir une autre."""


# --- Réglages -------------------------------------------------------------------------


@dataclass
class ProvisionConfig:
    ispc_url: str  # ex. https://vps.exemple.com:8080/remote/json.php
    ispc_user: str
    ispc_password: str
    cf_token: str
    cf_zone_id: str
    domaine: str  # domaine de base géré par Cloudflare, ex. youpii.africa
    vps_ip: str
    ssh_host: str
    ssh_user: str = "root"
    ssh_key: str = ""  # chemin de la clé privée ; vide = agent SSH ou clé par défaut
    ssh_port: int = 22
    ispc_server_id: int = 1
    # Serveur ISPConfig des e-mails (0 = le même que le web) : pour un serveur mail séparé.
    ispc_mail_server_id: int = 0
    ispc_verify_tls: bool = True
    ispc_client_template: int = 0  # modèle de client ISPConfig (limites), 0 = aucun
    php_version_id: int = 0  # server_php_id d'ISPConfig, 0 = PHP par défaut du serveur
    web_params_file: str = ""  # JSON facultatif qui complète/écrase les champs du site web
    client_params_file: str = ""  # idem pour le client
    wp_php: str = ""  # PHP utilisé par WP-CLI ; vide = premier PHP du serveur qui a mysqli

    REQUIRED = {
        "YOUPII_ISPC_URL": "ispc_url",
        "YOUPII_ISPC_USER": "ispc_user",
        "YOUPII_ISPC_PASSWORD": "ispc_password",
        "YOUPII_CF_TOKEN": "cf_token",
        "YOUPII_CF_ZONE_ID": "cf_zone_id",
        "YOUPII_DOMAINE": "domaine",
        "YOUPII_VPS_IP": "vps_ip",
    }

    @property
    def mail_server_id(self) -> int:
        return self.ispc_mail_server_id or self.ispc_server_id

    @classmethod
    def from_env(cls, env: dict | None = None) -> "ProvisionConfig":
        # Sur le serveur, les secrets (mot de passe ISPConfig, jeton Cloudflare) sont des fichiers.
        env = {**os.environ, **coffre.tous()} if env is None else env
        missing = [name for name in cls.REQUIRED if not env.get(name)]
        if missing:
            raise ProvisionError("Réglages manquants pour la mise en ligne : " + ", ".join(missing) + " (voir README).")
        values = {attr: env[name].strip() for name, attr in cls.REQUIRED.items()}
        values["domaine"] = clean_domain(values["domaine"])
        return cls(
            **values,
            ssh_host=env.get("YOUPII_SSH_HOST") or values["vps_ip"],
            ssh_user=env.get("YOUPII_SSH_USER", "root"),
            ssh_key=env.get("YOUPII_SSH_KEY", ""),
            ssh_port=int(env.get("YOUPII_SSH_PORT", "22")),
            ispc_server_id=int(env.get("YOUPII_ISPC_SERVER_ID", "1")),
            ispc_mail_server_id=int(env.get("YOUPII_ISPC_MAIL_SERVER_ID", "0")),
            ispc_verify_tls=env.get("YOUPII_ISPC_VERIFY_TLS", "1") not in ("0", "non", "false"),
            ispc_client_template=int(env.get("YOUPII_ISPC_CLIENT_TEMPLATE", "0")),
            php_version_id=int(env.get("YOUPII_ISPC_PHP_ID", "0")),
            web_params_file=env.get("YOUPII_ISPC_WEB_PARAMS", ""),
            client_params_file=env.get("YOUPII_ISPC_CLIENT_PARAMS", ""),
            wp_php=env.get("YOUPII_WP_PHP", ""),
        )


# --- Outils ---------------------------------------------------------------------------


def slugify(text: str, max_len: int = 30) -> str:
    """« KTEKDESIGN SARL » -> « ktekdesign-sarl » (lettres, chiffres, tirets)."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    text = re.sub(r"-(sarl|sa|sas|ets|ong|asbl)$", "", text)  # formes juridiques
    return (text[:max_len].rstrip("-")) or "site"


def clean_domain(value: str) -> str:
    """« https://youpii.youpihosting.com/ » -> « youpii.youpihosting.com ». Refuse le reste."""
    domain = re.sub(r"^[a-z]+://", "", value.strip().lower()).split("/")[0].strip(".")
    if not re.fullmatch(r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", domain):
        raise ProvisionError(f"YOUPII_DOMAINE invalide : « {value} ». Exemple attendu : youpihosting.com")
    return domain


def redact(command: str) -> str:
    """Masque les mots de passe d'une ligne de commande avant de l'afficher."""
    return re.sub(r"(--\w*pass\w*=)('[^']*'|\S+)", r"\1***", command)


def password(length: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def build_admin_plugin_archive(destination: Path) -> tuple[str, str]:
    """Construit un ZIP déterministe du plugin embarqué et renvoie (version, SHA-256)."""
    source = Path(__file__).resolve().parent.parent / "wordpress-plugin" / "youpii-admin"
    entrypoint = source / "youpii-admin.php"
    if not source.is_dir() or source.is_symlink() or not entrypoint.is_file() or entrypoint.is_symlink():
        raise ProvisionError("Sources du plugin WordPress Youpii absentes ou invalides.")

    header = entrypoint.read_text(encoding="utf-8")
    header_version = re.search(r"^\s*\*\s*Version:\s*([0-9]+\.[0-9]+\.[0-9]+)\s*$", header, re.M)
    constant_version = re.search(
        r"define\(['\"]YOUPII_ADMIN_VERSION['\"]\s*,\s*['\"]([0-9]+\.[0-9]+\.[0-9]+)['\"]\)",
        header,
    )
    if not header_version or not constant_version or header_version.group(1) != constant_version.group(1):
        raise ProvisionError("Version du plugin WordPress absente ou incohérente.")

    payload = []
    total_size = 0
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise ProvisionError(f"Le plugin WordPress contient un lien symbolique interdit : {path.name}")
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        if relative.is_absolute() or ".." in relative.parts:
            raise ProvisionError("Chemin invalide dans le plugin WordPress.")
        total_size += path.stat().st_size
        if total_size > 5 * 1024 * 1024:
            raise ProvisionError("Le plugin WordPress dépasse la taille maximale de 5 Mio.")
        payload.append((path, (Path("youpii-admin") / relative).as_posix()))

    destination = Path(destination)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path, archive_name in payload:
            info = zipfile.ZipInfo(archive_name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes())

    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    return header_version.group(1), digest


# --- Cloudflare -----------------------------------------------------------------------


class Cloudflare:
    API = "https://api.cloudflare.com/client/v4"

    def __init__(self, token: str, zone_id: str, http: httpx.Client | None = None):
        self.zone = zone_id
        self.http = http or httpx.Client(timeout=30)
        self.headers = {"Authorization": f"Bearer {token}"}

    def _call(self, method: str, path: str, **kwargs) -> dict:
        try:
            r = self.http.request(method, self.API + path, headers=self.headers, **kwargs)
            data = r.json() if r.content else {}
        except (httpx.HTTPError, ValueError) as err:
            raise ProvisionError(f"Cloudflare injoignable ({err}).") from err
        if r.status_code >= 400 or not data.get("success", False):
            errors = "; ".join(e.get("message", "") for e in data.get("errors", [])) or r.text[:200]
            raise ProvisionError(f"Cloudflare : {errors}")
        return data

    def find_record(self, name: str) -> dict | None:
        records = self._call("GET", f"/zones/{self.zone}/dns_records", params={"name": name})["result"]
        return records[0] if records else None

    def zone_for(self, domain: str) -> "Cloudflare | None":
        """La zone Cloudflare du compte qui gère ce domaine (domaine propre d'un client), sinon None."""
        try:
            zones = self._call("GET", "/zones", params={"name": domain})["result"]
        except ProvisionError:
            return None
        if not zones:
            return None
        other = Cloudflare.__new__(Cloudflare)
        other.zone, other.http, other.headers = zones[0]["id"], self.http, self.headers
        return other

    def delete_record(self, name: str) -> bool:
        record = self.find_record(name)
        if not record:
            return False
        self._call("DELETE", f"/zones/{self.zone}/dns_records/{record['id']}")
        return True

    def ensure_record(self, kind: str, name: str, content: str, priority: int | None = None) -> None:
        """Enregistrement non proxifié (MX, TXT...) ; créé s'il n'existe pas déjà avec ce contenu."""
        records = self._call("GET", f"/zones/{self.zone}/dns_records", params={"name": name, "type": kind})["result"]
        if any(r.get("content") == content for r in records):
            return
        body = {"type": kind, "name": name, "content": content, "ttl": 1, "comment": "Youpi"}
        if priority is not None:
            body["priority"] = priority
        self._call("POST", f"/zones/{self.zone}/dns_records", json=body)

    def ensure_a_record(self, name: str, ip: str) -> str:
        """Crée (ou corrige) l'enregistrement A, proxifié par Cloudflare. Renvoie son identifiant."""
        body = {"type": "A", "name": name, "content": ip, "proxied": True, "ttl": 1, "comment": "Youpi"}
        existing = self.find_record(name)
        if existing:
            if existing.get("content") != ip or not existing.get("proxied"):
                self._call("PUT", f"/zones/{self.zone}/dns_records/{existing['id']}", json=body)
            return existing["id"]
        return self._call("POST", f"/zones/{self.zone}/dns_records", json=body)["result"]["id"]


    # Règles de zone (« rulesets ») : chaque règle Youpi liste les hôtes des sites clients,
    # et l'on n'y touche qu'en ajoutant un hôte. Les autres règles de la zone sont conservées.
    def _ensure_host_rule(self, phase: str, description: str, build: Callable[[list[str]], dict], name: str) -> None:
        path = f"/zones/{self.zone}/rulesets/phases/{phase}/entrypoint"
        try:
            ruleset = self._call("GET", path)["result"]
        except ProvisionError as err:
            if "could not find" not in str(err).lower() and "not found" not in str(err).lower():
                raise
            ruleset = None
        if not ruleset:
            self._call("PUT", path, json={"rules": [build([name])]})
            return
        rule = next((r for r in ruleset.get("rules", []) if r.get("description") == description), None)
        if rule is None:
            self._call("POST", f"/zones/{self.zone}/rulesets/{ruleset['id']}/rules", json=build([name]))
            return
        hosts = _hosts_of(rule.get("expression", ""))
        if name not in hosts or build(hosts) != {k: rule.get(k) for k in build(hosts)}:
            # Hôte manquant, ou réglages Youpi changés depuis : la règle est réécrite.
            hosts = hosts if name in hosts else hosts + [name]
            self._call("PATCH", f"/zones/{self.zone}/rulesets/{ruleset['id']}/rules/{rule['id']}",
                       json=build(hosts))

    # Mode SSL entre Cloudflare et le serveur, par site : « flexible » (le serveur parle en HTTP)
    # ou « strict » (HTTPS avec un certificat d'origine Cloudflare posé sur le site). Une règle
    # de configuration par mode liste les sites concernés.
    RULE_NAME = "Youpi : SSL flexible pour les sites clients"
    RULE_NAMES = {"flexible": RULE_NAME, "strict": "Youpi : SSL strict pour les sites clients"}
    PHASE = "http_config_settings"

    def ensure_ssl(self, name: str, mode: str = "flexible") -> None:
        self._ensure_host_rule(self.PHASE, self.RULE_NAMES[mode], lambda hosts: self._rule(hosts, mode), name)

    def ensure_flexible_ssl(self, name: str) -> None:
        self.ensure_ssl(name, "flexible")

    def _rule(self, hosts: list[str], mode: str = "flexible") -> dict:
        return {
            "action": "set_config",
            "action_parameters": {"ssl": mode},
            "expression": _host_in(hosts),
            "description": self.RULE_NAMES[mode],
            "enabled": True,
        }

    def origin_certificate(self, hostnames: list[str]) -> tuple[str, str]:
        """Certificat d'origine Cloudflare (15 ans) pour ces noms : (certificat PEM, clé PEM).
        La clé privée est créée ici et ne quitte jamais le serveur (seule la demande CSR part)."""
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        csr = (
            x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostnames[0])]))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in hostnames]), critical=False)
            .sign(key, hashes.SHA256())
        )
        body = {
            "csr": csr.public_bytes(serialization.Encoding.PEM).decode(),
            "hostnames": hostnames,
            "request_type": "origin-rsa",
            "requested_validity": 5475,
        }
        cert = self._call("POST", "/certificates", json=body)["result"]["certificate"]
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption()).decode()
        return cert, pem

    # Cache agressif (règles de cache Cloudflare, disponibles sur l'offre gratuite) :
    # - pages HTML gardées 7 jours en périphérie, 5 minutes dans le navigateur, sauf
    #   administration, API, aperçus et visiteurs connectés ; vidées à chaque modification
    #   (publication par Youpi, ou modification dans l'admin WordPress via le thème) ;
    # - fichiers statiques (CSS, JS, images, polices) gardés 1 an partout.
    CACHE_PHASE = "http_request_cache_settings"
    CACHE_PAGES = "Youpi : cache des pages"
    CACHE_STATIC = "Youpi : cache des fichiers statiques"
    PAGE_EDGE_TTL = config.CACHE_PAGES_JOURS * 24 * 3600
    PAGE_BROWSER_TTL = config.CACHE_NAVIGATEUR_SECONDES
    STATIC_TTL = config.CACHE_STATIQUES_JOURS * 24 * 3600
    NO_CACHE = (
        'http.request.uri.path contains "/wp-admin" or http.request.uri.path contains "/wp-login.php" '
        'or http.request.uri.path contains "/wp-json" or http.request.uri.path contains "/wp-cron.php" '
        'or http.request.uri.path contains "xmlrpc.php" or http.request.uri.query contains "rest_route" '
        'or http.request.uri.query contains "preview=" or http.request.uri.query contains "customize_changeset" '
        'or http.cookie contains "wordpress_logged_in" or http.cookie contains "wp-postpass" '
        'or http.cookie contains "comment_author" or http.cookie contains "woocommerce_"'
    )
    STATIC_EXTENSIONS = ("css", "js", "mjs", "png", "jpg", "jpeg", "gif", "webp", "avif", "svg", "ico",
                         "woff", "woff2", "ttf", "otf", "eot", "mp4", "webm", "mp3", "pdf")

    def ensure_cache_rules(self, name: str) -> None:
        self._ensure_host_rule(self.CACHE_PHASE, self.CACHE_PAGES, self._cache_pages_rule, name)
        # Après la règle des pages : ses durées l'emportent pour les fichiers statiques.
        self._ensure_host_rule(self.CACHE_PHASE, self.CACHE_STATIC, self._cache_static_rule, name)

    def _cache_pages_rule(self, hosts: list[str]) -> dict:
        return {
            "action": "set_cache_settings",
            "action_parameters": {
                "cache": True,
                "edge_ttl": {
                    "mode": "override_origin",
                    "default": self.PAGE_EDGE_TTL,
                    # Redirections et erreurs : jamais gardées en cache.
                    "status_code_ttl": [{"status_code_range": {"from": 300, "to": 599}, "value": 0}],
                },
                "browser_ttl": {"mode": "override_origin", "default": self.PAGE_BROWSER_TTL},
                "serve_stale": {"disable_stale_while_updating": False},
            },
            "expression": f"{_host_in(hosts)} and not ({self.NO_CACHE})",
            "description": self.CACHE_PAGES,
            "enabled": True,
        }

    def _cache_static_rule(self, hosts: list[str]) -> dict:
        extensions = " ".join(f'"{e}"' for e in self.STATIC_EXTENSIONS)
        return {
            "action": "set_cache_settings",
            "action_parameters": {
                "cache": True,
                "edge_ttl": {"mode": "override_origin", "default": self.STATIC_TTL},
                "browser_ttl": {"mode": "override_origin", "default": self.STATIC_TTL},
            },
            "expression": f"{_host_in(hosts)} and http.request.uri.path.extension in {{{extensions}}}",
            "description": self.CACHE_STATIC,
            "enabled": True,
        }

    # Défi anti-robots de Cloudflare (presque toujours invisible pour une personne) sur la page
    # de connexion de WordPress : les robots qui essaient des mots de passe sont arrêtés chez
    # Cloudflare. fail2ban sur le serveur ne voit que les adresses de Cloudflare et ne peut
    # donc pas les bannir. L'API de Youpi (wp-json) n'est pas concernée.
    FIREWALL_PHASE = "http_request_firewall_custom"
    LOGIN_RULE = "Youpi : défi anti-robots sur la connexion WordPress"

    def ensure_login_challenge(self, name: str) -> None:
        self._ensure_host_rule(self.FIREWALL_PHASE, self.LOGIN_RULE, self._login_rule, name)

    def _login_rule(self, hosts: list[str]) -> dict:
        return {
            "action": "managed_challenge",
            "expression": (f'{_host_in(hosts)} and (http.request.uri.path eq "/wp-login.php" '
                           f'or http.request.uri.path eq "/xmlrpc.php")'),
            "description": self.LOGIN_RULE,
            "enabled": True,
        }

    # --- Workers (bannière des sites gratuits) ---

    def account_id(self) -> str:
        return os.environ.get("YOUPII_CF_ACCOUNT_ID", "").strip() or \
            self._call("GET", f"/zones/{self.zone}")["result"]["account"]["id"]

    def upload_worker(self, name: str, module_name: str, code: str, bindings: list[dict]) -> None:
        """Envoie (ou remplace) un Worker au format module. Le jeton doit avoir « Workers Scripts : Edit »."""
        metadata = {"main_module": module_name, "compatibility_date": "2026-12-01", "bindings": bindings}
        self._call("PUT", f"/accounts/{self.account_id()}/workers/scripts/{name}", files={
            "metadata": (None, json.dumps(metadata), "application/json"),
            module_name: (module_name, code, "application/javascript+module"),
        })

    def delete_worker(self, name: str) -> None:
        self._call("DELETE", f"/accounts/{self.account_id()}/workers/scripts/{name}", params={"force": "true"})

    def worker_routes(self) -> list[dict]:
        return self._call("GET", f"/zones/{self.zone}/workers/routes")["result"]

    def ensure_worker_routes(self, routes: dict[str, str | None]) -> None:
        """Routes du Worker dans la zone : {motif: nom du Worker, ou None pour « pas de Worker »}.
        Le jeton doit avoir « Workers Routes : Edit »."""
        existing = {r["pattern"]: r for r in self.worker_routes()}
        for pattern, script in routes.items():
            body = {"pattern": pattern, **({"script": script} if script else {})}
            current = existing.get(pattern)
            if current is None:
                self._call("POST", f"/zones/{self.zone}/workers/routes", json=body)
            elif (current.get("script") or None) != script:
                self._call("PUT", f"/zones/{self.zone}/workers/routes/{current['id']}", json=body)

    def delete_worker_routes(self, patterns: list[str]) -> None:
        for route in self.worker_routes():
            if route["pattern"] in patterns:
                self._call("DELETE", f"/zones/{self.zone}/workers/routes/{route['id']}")

    def purge_hosts(self, hosts: list[str]) -> None:
        """Vide le cache Cloudflare de ces sites (purge par nom d'hôte, toutes offres)."""
        self._call("POST", f"/zones/{self.zone}/purge_cache", json={"hosts": hosts})


def _host_in(hosts: list[str]) -> str:
    listed = " ".join(f'"{h}"' for h in hosts)
    return f"(http.host in {{{listed}}})"


def _hosts_of(expression: str) -> list[str]:
    """Hôtes listés dans « (http.host in {...}) » au début d'une expression de règle."""
    match = re.match(r"\(http\.host in \{([^}]*)\}\)", expression)
    return re.findall(r'"([^"]+)"', match.group(1)) if match else []


# --- ISPConfig (API distante JSON, ISPConfig 3.1+) ---------------------------------------


class ISPConfig:
    """Client de /remote/json.php. Chaque fonction de l'API prend ses paramètres par nom."""

    def __init__(self, url: str, user: str, password: str, verify: bool = True, http: httpx.Client | None = None):
        self.url = url
        self.http = http or httpx.Client(timeout=60, verify=verify)
        self.user, self.password = user, password
        self.session_id: str | None = None

    def call(self, method: str, **params):
        if method != "login" and not self.session_id:
            self.login()
        body = params if method == "login" else {"session_id": self.session_id, **params}
        try:
            r = self.http.post(f"{self.url}?{method}", json=body)
        except httpx.HTTPError as err:
            raise ProvisionError(f"ISPConfig injoignable ({err}).") from err
        try:
            data = r.json()
        except ValueError as err:
            raise ProvisionError(f"ISPConfig {method} : réponse illisible (HTTP {r.status_code}).") from err
        if data.get("code") != "ok":
            # Les erreurs SQL d'ISPConfig recopient toute la requête : on garde le début.
            message = str(data.get("message") or data).split(" INSERT INTO", 1)[0].split(" UPDATE ", 1)[0]
            raise ProvisionError(f"ISPConfig {method} : {message[:300]}")
        return data.get("response")

    def login(self) -> None:
        self.session_id = self.call("login", username=self.user, password=self.password)

    def logout(self) -> None:
        if self.session_id:
            try:
                self.call("logout")
            finally:
                self.session_id = None

    # Raccourcis utilisés par la mise en ligne
    def client_by_username(self, username: str) -> dict | None:
        try:
            result = self.call("client_get_by_username", username=username)
        except ProvisionError as err:
            # ISPConfig répond par une erreur (et non une réponse vide) quand le client n'existe pas.
            if "no user account" in str(err).lower():
                return None
            raise
        return result or None

    def web_domain_by_name(self, domain: str) -> dict | None:
        result = self.call("sites_web_domain_get", primary_id={"domain": domain})
        return result[0] if result else None


# Champs de sites_web_domain_get à ne pas renvoyer dans sites_web_domain_update.
WEB_READONLY = ("domain_id", "sys_userid", "sys_groupid", "sys_perm_user", "sys_perm_group", "sys_perm_other")


MEMORY_VALUE = re.compile(r"^[0-9]{1,5}[KMG]?$")
LIMIT_INI_KEYS = ("memory_limit", "max_execution_time", "max_input_time")


def php_limits(pro: bool, custom_php_ini: str = "") -> dict:
    """Plafonds PHP du site selon l'offre : un site gourmand ralentit lui-même, pas les autres.
    Processus PHP à la demande (rien quand personne ne visite), nombre maximal, mémoire et
    durée par requête. Les autres lignes de custom_php_ini sont gardées."""
    children = max(1, config.PHP_PROCESSUS_PRO if pro else config.PHP_PROCESSUS_GRATUIT)
    memory = config.PHP_MEMOIRE_PRO if pro else config.PHP_MEMOIRE_GRATUIT
    if not MEMORY_VALUE.match(memory):
        raise ProvisionError(f"Valeur de mémoire PHP invalide : {memory!r} (ex. 256M).")
    seconds = max(10, config.PHP_DUREE_MAX)
    kept = [line for line in (custom_php_ini or "").splitlines()
            if line.split("=", 1)[0].strip().lower() not in LIMIT_INI_KEYS]
    ini = kept + [f"memory_limit = {memory}", f"max_execution_time = {seconds}", f"max_input_time = {seconds}"]
    return {
        "pm": "ondemand",
        "pm_max_children": children,
        "pm_start_servers": 1,
        "pm_min_spare_servers": 1,
        "pm_max_spare_servers": min(2, children),
        "pm_process_idle_timeout": 10,
        "pm_max_requests": 500,  # processus recyclé de temps en temps (fuites de mémoire des extensions)
        "custom_php_ini": "\n".join(line for line in ini if line.strip()),
    }


def web_domain_params(cfg: ProvisionConfig, domain: str) -> dict:
    """Champs du site web. Basés sur un site créé dans l'interface d'ISPConfig 3.2 ;
    à ajuster si besoin avec YOUPII_ISPC_WEB_PARAMS (fichier JSON)."""
    params = {
        "server_id": cfg.ispc_server_id,
        "ip_address": "*",
        "ipv6_address": "",
        "domain": domain,
        "type": "vhost",
        "parent_domain_id": 0,
        "vhost_type": "name",
        "hd_quota": config.DISQUE_GRATUIT_MO,
        "traffic_quota": -1,
        "cgi": "n",
        "ssi": "n",
        "suexec": "y",
        "errordocs": 1,
        "is_subdomainwww": 0,
        "subdomain": "none",
        "php": "php-fpm",
        "server_php_id": cfg.php_version_id,
        "ruby": "n",
        "python": "n",
        "perl": "n",
        "redirect_type": "",
        "redirect_path": "",
        "seo_redirect": "",
        "rewrite_to_https": "n",  # Cloudflare sert le HTTPS
        "ssl": "n",
        "ssl_letsencrypt": "n",
        "stats_type": "",
        "allow_override": "All",
        "apache_directives": "",
        "nginx_directives": "",
        "php_open_basedir": "",
        "backup_interval": "none",
        "backup_copies": 1,
        "active": "y",
        "traffic_quota_lock": "n",
        "http_port": 80,
        "https_port": 443,
        # Options oui/non d'ISPConfig 3.2 (une valeur vide est refusée en mode strict)
        "php_fpm_use_socket": "y",
        "php_fpm_chroot": "n",
        "enable_pagespeed": "n",
        "ssl_letsencrypt_exclude": "n",
        # Apache ne suit que les liens symboliques du propriétaire du site : un client ne peut pas
        # faire servir un fichier d'un autre client (ex. son wp-config.php) par un lien.
        "disable_symlinknotowner": "y",
        "proxy_protocol": "n",
        "backup_format_web": "default",
        "backup_format_db": "gzip",
        "backup_excludes": "",
        "log_retention": config.JOURNAUX_JOURS,
        "rewrite_rules": "",
        "stats_password": "",
        "directive_snippets_id": 0,
        **php_limits(pro=False),
    }
    if cfg.web_params_file:
        params.update(json.loads(Path(cfg.web_params_file).read_text(encoding="utf-8")))
    return params


# --- Serveur (SSH) ------------------------------------------------------------------------


class Shell(Protocol):
    def run(self, command: str, timeout: int = 300, stdin: str | None = None) -> str: ...
    def upload(self, local: str, remote: str) -> None: ...


class SSHShell:
    """Commandes sur le VPS par SSH (paramiko)."""

    def __init__(self, host: str, user: str, key: str = "", port: int = 22):
        import paramiko

        self.client = paramiko.SSHClient()
        self.client.load_system_host_keys()
        known = os.environ.get("YOUPII_SSH_KNOWN_HOSTS", "")
        first_contact = bool(known) and not Path(known).is_file()
        if known and not first_contact:
            # Clé du VPS connue : toute autre clé est refusée (pas d'interception possible).
            self.client.load_host_keys(known)
            self.client.set_missing_host_key_policy(paramiko.RejectPolicy())
        else:
            # Premier contact (ou pas de fichier réglé) : on accepte la clé de notre VPS ;
            # avec YOUPII_SSH_KNOWN_HOSTS, elle est enregistrée et exigée ensuite.
            self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            self.client.connect(host, port=port, username=user, key_filename=key or None, timeout=20)
        except Exception as err:  # noqa: BLE001 - message clair pour l'utilisateur
            raise ProvisionError(f"Connexion SSH à {user}@{host} impossible : {err}") from err
        if first_contact:
            try:
                Path(known).parent.mkdir(parents=True, exist_ok=True)
                self.client.save_host_keys(known)
            except OSError as err:
                log.warning("clé SSH du VPS non enregistrée dans %s : %s", known, err)

    def run(self, command: str, timeout: int = 300, stdin: str | None = None) -> str:
        if not command_allowed(command):
            # Garde-fou : Youpi ne fait rien d'autre sur le serveur que gérer les sites des clients.
            log.error("commande SSH refusée : %s", redact(command)[:300])
            raise ProvisionError("Commande refusée par Youpi (hors des actions permises sur le serveur).")
        # Les secrets passent par l'entrée standard : en argument, ils seraient visibles dans
        # la liste des processus par les autres utilisateurs du serveur (les sites clients).
        channel_in, stdout, stderr = self.client.exec_command(command, timeout=timeout)
        if stdin is not None:
            channel_in.write(stdin)
            channel_in.channel.shutdown_write()
        out = stdout.read().decode(errors="replace")
        status = stdout.channel.recv_exit_status()
        if status != 0:
            err = stderr.read().decode(errors="replace").strip()
            err = err or out.strip()
            # Le début de l'erreur dit ce qui s'est passé ; la fin, où. On garde les deux.
            detail = err if len(err) <= 1200 else err[:800] + "\n[...]\n" + err[-300:]
            raise ProvisionError(f"Commande échouée sur le serveur ({status}) : {redact(command)[:300]}\n{detail}")
        return out

    def upload(self, local: str, remote: str) -> None:
        sftp = self.client.open_sftp()
        try:
            sftp.put(local, remote)
        finally:
            sftp.close()

    def close(self) -> None:
        self.client.close()


from .garde_ssh import command_allowed  # noqa: E402 - liste blanche des commandes SSH


# WP-CLI tourne en root et sous l'utilisateur de chaque site : version fixée et empreinte
# SHA-512 contrôlée avant installation (empreintes publiées avec chaque version de wp-cli).
WP_CLI_URL = os.environ.get("YOUPII_WPCLI_URL",
                            "https://github.com/wp-cli/wp-cli/releases/download/v2.12.0/wp-cli-2.12.0.phar")
WP_CLI_SHA512 = os.environ.get("YOUPII_WPCLI_SHA512",
                               "be928f6b8ca1e8dfb9d2f4b75a13aa4aee0896f8a9a0a1c45cd5d2c98605e6172e6d014dda2e27f88c98befc16c040cbb2bd1bfa121510ea5cdf5f6a30fe8832")


def wp_cli_install_command() -> str:
    """Télécharge WP-CLI dans un fichier temporaire et ne l'installe que si l'empreinte est la bonne."""
    if not re.fullmatch(r"[0-9a-f]{128}", WP_CLI_SHA512):
        raise ProvisionError("YOUPII_WPCLI_SHA512 invalide (128 caractères hexadécimaux attendus)")
    q = shlex.quote
    return ("test -x /usr/local/bin/wp || (t=$(mktemp) && "
            f"curl -fsSL -o \"$t\" {q(WP_CLI_URL)} && "
            f"echo {q(WP_CLI_SHA512 + '  ')}\"$t\" | sha512sum -c --quiet - && "
            "install -m 755 -o root -g root \"$t\" /usr/local/bin/wp; r=$?; rm -f \"$t\"; exit $r)")
HTACCESS = """# BEGIN WordPress
<IfModule mod_rewrite.c>
RewriteEngine On
RewriteRule .* - [E=HTTP_AUTHORIZATION:%{HTTP:Authorization}]
RewriteBase /
RewriteRule ^index\\.php$ - [L]
RewriteCond %{REQUEST_FILENAME} !-f
RewriteCond %{REQUEST_FILENAME} !-d
RewriteRule . /index.php [L]
</IfModule>
# END WordPress
"""
# Archives officielles de WordPress déjà traduites, par langue de WordPress.
WP_TARBALLS = {
    "fr_FR": "https://fr.wordpress.org/latest-fr_FR.tar.gz",
    "en_US": "https://wordpress.org/latest.tar.gz",
    "pt_PT": "https://pt.wordpress.org/latest-pt_PT.tar.gz",
    "pt_BR": "https://br.wordpress.org/latest-pt_BR.tar.gz",
}
WP_TARBALL = WP_TARBALLS["fr_FR"]

# Derrière le proxy Cloudflare, WordPress doit savoir que le visiteur est en HTTPS.
WP_CONFIG_EXTRA = (
    "if (isset($_SERVER['HTTP_X_FORWARDED_PROTO']) && $_SERVER['HTTP_X_FORWARDED_PROTO'] === 'https') "
    "{ $_SERVER['HTTPS'] = 'on'; }"
)


# Tâches planifiées de WordPress lancées par le système, toutes les 10 minutes, un site après
# l'autre en priorité basse, au lieu du WP-Cron déclenché par les visites (qui ralentit les
# pages et multiplie les processus PHP). Seuls les sites où DISABLE_WP_CRON est posé.
WPCRON_SCRIPT = r"""#!/bin/sh
# Youpi : tâches planifiées des sites WordPress (WP-Cron désactivé dans wp-config.php).
# PHP avec l'extension mysqli (le « php » par défaut du serveur peut ne pas l'avoir).
PHP=${YOUPI_PHP:-}
if [ -z "$PHP" ]; then
  for p in php $(ls -r /usr/bin/php[0-9]* 2>/dev/null); do
    "$p" -r 'exit(extension_loaded("mysqli") ? 0 : 1);' 2>/dev/null && PHP=$(command -v "$p") && break
  done
fi
[ -n "$PHP" ] || exit 1
for cfg in /var/www/clients/client*/web*/web/wp-config.php; do
  dir=${cfg%/wp-config.php}
  base=${dir%/web}
  # Liens symboliques refusés : le client contrôle le contenu de son dossier web.
  [ -L "$base" ] || [ -L "$dir" ] || [ -L "$cfg" ] && continue
  [ -f "$cfg" ] || continue
  grep -q DISABLE_WP_CRON "$cfg" || continue
  owner=$(stat -c %U "$dir")
  case "$owner" in web[0-9]*) ;; *) continue ;; esac
  timeout 300 nice -n 10 sudo -u "$owner" -- env HOME="$base/tmp" WP_CLI_CACHE_DIR="$base/tmp/.wp-cli/cache" \
    "$PHP" /usr/local/bin/wp --path="$dir" cron event run --due-now --quiet >/dev/null 2>&1
done
# Sites du cœur WordPress commun : configuration dans private/, cœur dans __DIR__COMMUN.
for cfg in /var/www/clients/client*/web*/private/wp-config.php; do
  base=${cfg%/private/wp-config.php}
  [ -L "$base" ] || [ -L "$base/private" ] || [ -L "$cfg" ] || [ -L "$base/web" ] && continue
  [ -f "$cfg" ] && [ -f "$base/web/index.php" ] || continue
  grep -q DISABLE_WP_CRON "$cfg" || continue
  owner=$(stat -c %U "$cfg")
  case "$owner" in web[0-9]*) ;; *) continue ;; esac
  [ "$owner" = "$(stat -c %U "$base/web")" ] || continue
  if grep -q "/current-pilote/" "$base/web/index.php"; then l=current-pilote; else l=current; fi
  timeout 300 nice -n 10 sudo -u "$owner" -- env -C "$base" HOME="$base/tmp" WP_CLI_CACHE_DIR="$base/tmp/.wp-cli/cache" \
    YOUPI_SITE_CONFIG="$cfg" "$PHP" /usr/local/bin/wp --path="__DIR__COMMUN/$l" cron event run --due-now --quiet >/dev/null 2>&1
done
"""
def server_setup_script() -> str:
    """Script root, lancé une fois sur le serveur à l'installation (deploy/preparer-serveur.sh) :
    WP-CLI vérifié, tâches planifiées de WordPress. Youpi n'écrit jamais lui-même hors des
    dossiers des sites de ses clients."""
    return ("#!/bin/sh\nset -eu\n"
            + wp_cli_install_command() + "\n"
            # Utilisateur sans droits pour le SFTP de Youpi (deploy/youpi-ssh-garde).
            + "id youpi-depot >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent "
              "--shell /usr/sbin/nologin youpi-depot\n"
            + "cat > /usr/local/bin/youpi-wpcron.tmp <<'YOUPI_FIN'\n"
            + WPCRON_SCRIPT.replace("__DIR__COMMUN", wp_commun.coeur_dir()) + "YOUPI_FIN\n"
            + "chmod 755 /usr/local/bin/youpi-wpcron.tmp && mv /usr/local/bin/youpi-wpcron.tmp /usr/local/bin/youpi-wpcron\n"
            + "cat > /etc/cron.d/youpi-wpcron <<'YOUPI_FIN'\n" + wpcron_crontab() + "YOUPI_FIN\n"
            + "chmod 644 /etc/cron.d/youpi-wpcron\n"
            # Cœur WordPress commun : outil root de mise à jour, chargeur, extension commune.
            + "cat > /usr/local/sbin/youpi-wp-coeur.tmp <<'YOUPI_FIN'\n" + wp_commun.coeur_script() + "YOUPI_FIN\n"
            + "chmod 700 /usr/local/sbin/youpi-wp-coeur.tmp && mv /usr/local/sbin/youpi-wp-coeur.tmp /usr/local/sbin/youpi-wp-coeur\n"
            + "/usr/local/sbin/youpi-wp-coeur preparer\n"
            + "echo 'Serveur prêt pour les sites Youpi (WP-CLI, tâches planifiées, cœur WordPress commun).'\n")


def wpcron_crontab() -> str:
    minutes = min(59, max(1, config.WPCRON_MINUTES))
    return ("# Youpi : tâches planifiées de WordPress\n"
            f"*/{minutes} * * * * root flock -n /run/youpi-wpcron.lock /usr/local/bin/youpi-wpcron\n")
DB_USER = re.compile(r"^[a-z0-9_]{1,32}$")


DBPASS_MARK = "__YOUPII_DBPASS__"
# Remplace la marque par le mot de passe lu sur l'entrée standard (lettres et chiffres seulement).
SET_DBPASS_PHP = (
    '$f=$argv[1];$p=rtrim(fgets(STDIN),"\\r\\n");'
    'if(!preg_match("/^[A-Za-z0-9]+$/",$p)){fwrite(STDERR,"mot de passe invalide");exit(2);}'
    '$c=file_get_contents($f);'
    'if(substr_count($c,"__YOUPII_DBPASS__")!==1){fwrite(STDERR,"marque absente");exit(3);}'
    'file_put_contents($f,str_replace("__YOUPII_DBPASS__",$p,$c));'
)


# --- Orchestration --------------------------------------------------------------------------


@dataclass
class OnlineSite:
    """Ce qu'il faut garder d'un site mis en ligne (enregistré à côté des versions)."""

    url: str
    domain: str
    ispc_client_id: int = 0
    ispc_domain_id: int = 0
    ispc_username: str = ""
    ispc_password: str = ""
    db_name: str = ""
    db_user: str = ""
    db_password: str = ""
    wp_admin_user: str = ""
    wp_admin_password: str = ""
    wp_app_password: str = ""
    # True seulement quand le client ISPConfig est celui du compte vérifié du même client Youpi.
    client_existant: bool = False
    # E-mail vérifié (compte Youpi, ou e-mail du brief s'il est celui d'un compte vérifié) :
    # contact du client ISPConfig et de l'administrateur WordPress. Obligatoire pour publier.
    email_compte: str = ""
    # Clé partagée avec le thème WordPress : signe les demandes « videz le cache » envoyées
    # quand le client modifie son site dans l'admin.
    purge_secret: str = ""
    # Clé dédiée au handoff SSO WordPress -> Youpii, distincte de la clé de purge cache.
    admin_secret: str = ""
    site_id: str = ""
    etapes: list[str] = field(default_factory=list)

    def save(self, path: Path) -> None:
        # Mots de passe (WordPress, base, ISPConfig) : lisible par Youpi seulement.
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "OnlineSite | None":
        return cls(**json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None


# Champs du client ISPConfig 3.2 qui n'acceptent pas une valeur vide (MySQL en mode strict).
# Repris de l'exemple officiel remote_client/client_add.php, plus les options oui/non.
CLIENT_DEFAULTS = {
    "gender": "",
    "contact_firstname": "",
    "vat_id": "",
    "company_id": "",
    "fax": "",
    "internet": "",
    "icq": "",
    "paypal_email": "",
    "locked": "n",
    "canceled": "n",
    "limit_cron_type": "url",
    "limit_cron_frequency": 5,
    "limit_web_ip": "",
    "limit_mailalias": 0,
    "limit_mailaliasdomain": 0,
    "limit_mailforward": 0,
    "limit_mailcatchall": 0,
    "limit_mailrouting": 0,
    "limit_mail_wblist": 0,
    "limit_mailfilter": 0,
    "limit_fetchmail": 0,
    "limit_mailquota": 0,
    "limit_spamfilter_wblist": 0,
    "limit_spamfilter_user": 0,
    "limit_spamfilter_policy": 0,
    "limit_mail_backup": "y",
    "limit_cgi": "n",
    "limit_ssi": "n",
    "limit_perl": "n",
    "limit_ruby": "n",
    "limit_python": "n",
    "force_suexec": "y",
    "limit_hterror": "n",
    "limit_wildcard": "n",
    "limit_ssl": "n",
    "limit_ssl_letsencrypt": "n",
    "limit_backup": "y",
    "limit_directive_snippets": "n",
    "limit_webdav_user": 0,
    "limit_dns_slave_zone": 0,
    "limit_dns_record": 0,
    "limit_database_user": 1,
    "limit_database_quota": -1,
    "limit_openvz_vm": 0,
    "limit_openvz_vm_template_id": 0,
    "limit_aps": 0,
}


class Provisioner:
    def __init__(
        self,
        cfg: ProvisionConfig,
        ispc: ISPConfig | None = None,
        cloudflare: Cloudflare | None = None,
        shell_factory: Callable[[], Shell] | None = None,
        progress: Callable[[str], None] = print,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.cfg = cfg
        self.ispc = ispc or ISPConfig(cfg.ispc_url, cfg.ispc_user, cfg.ispc_password, cfg.ispc_verify_tls)
        self.cf = cloudflare or Cloudflare(cfg.cf_token, cfg.cf_zone_id)
        self.shell_factory = shell_factory or (lambda: SSHShell(cfg.ssh_host, cfg.ssh_user, cfg.ssh_key, cfg.ssh_port))
        self.progress = progress
        self.sleep = sleep

    # 1. DNS
    def dns(self, site: OnlineSite) -> None:
        self.progress(f"Sous-domaine {site.domain} sur Cloudflare...")
        existing = self.cf.find_record(site.domain)
        if existing and existing.get("comment") != "Youpi":
            # Adresse déjà utilisée hors de Youpi : on ne la détourne jamais.
            raise AddressTaken(f"L'adresse {site.domain} est déjà utilisée. Choisissez-en une autre.")
        self.cf.ensure_a_record(site.domain, self.cfg.vps_ip)
        site.etapes.append("dns")

    def cache_rules(self, site: OnlineSite) -> None:
        try:
            self.cf.ensure_cache_rules(site.domain)
        except ProvisionError as err:
            # Jeton sans le droit « Cache Rules » : le site marche, mais sans cache agressif.
            self.progress(f"Attention : règles de cache Cloudflare non créées ({err}).")
        try:
            self.cf.ensure_login_challenge(site.domain)
        except ProvisionError as err:
            # Jeton sans le droit « Zone WAF » : le site marche, fail2ban protège le serveur en direct.
            self.progress(f"Attention : défi anti-robots de la connexion non créé ({err}).")

    def ssl_rule(self, site: OnlineSite, mode: str = "flexible") -> None:
        try:
            self.cf.ensure_ssl(site.domain, mode)
        except ProvisionError as err:
            # Le jeton n'a peut-être pas le droit de modifier les règles : on prévient sans bloquer.
            label = "Full (strict)" if mode == "strict" else "Flexible"
            self.progress(f"Attention : règle SSL Cloudflare non créée ({err}). "
                          f"Mettez {site.domain} en SSL « {label} » dans Cloudflare.")

    def origin_ssl(self, site: OnlineSite, web: dict) -> dict:
        """Pose le certificat d'origine Cloudflare sur le site (mode strict), une fois."""
        if "ssl_origine" in site.etapes:
            return web
        self.progress("Certificat HTTPS du site (Cloudflare -> serveur)...")
        cert, key = origin_cert(self.cf, self.cfg.domaine)
        params = {k: v for k, v in web.items() if k not in WEB_READONLY}
        params.update(ssl_params(site.domain, cert, key))
        self.ispc.call("sites_web_domain_update", client_id=site.ispc_client_id,
                       primary_id=site.ispc_domain_id, params=params)
        site.etapes.append("ssl_origine")
        return self.ispc.call("sites_web_domain_get", primary_id=site.ispc_domain_id)

    # 2. ISPConfig
    def client(self, site: OnlineSite, brief) -> None:
        self.progress("Client dans ISPConfig...")
        existing = self.ispc.client_by_username(site.ispc_username)
        if existing and not site.client_existant:
            # Ce nom de client appartient à quelqu'un d'autre : jamais de site chez un autre client.
            base = site.ispc_username[:17]
            for i in range(2, 100):
                candidate = f"{base}{i}"
                if not self.ispc.client_by_username(candidate):
                    site.ispc_username, existing = candidate, None
                    break
            else:
                raise ProvisionError("Impossible de trouver un identifiant client libre dans ISPConfig.")
        if existing:
            # Client qui a déjà un site (même compte Youpi) : un site et une base de plus.
            site.ispc_client_id = int(existing["client_id"])
            self._make_room(site.ispc_client_id)
        else:
            site.ispc_password = site.ispc_password or password()
            c = brief.coordonnees
            params = {
                "company_name": brief.nom,
                "contact_name": brief.nom,
                "customer_no": "",
                "street": c.adresse,
                "zip": "",
                "city": brief.ville,
                "state": "",
                "country": "BJ" if brief.pays.lower().startswith(("bénin", "benin")) else "",
                "telephone": c.telephone,
                "mobile": c.whatsapp,
                "email": site.email_compte,
                "notes": "Créé par Youpi",
                "username": site.ispc_username,
                "password": site.ispc_password,
                "language": "fr",
                "usertheme": "default",
                "template_master": self.cfg.ispc_client_template,
                "template_additional": "",
                "default_webserver": self.cfg.ispc_server_id,
                "default_dbserver": self.cfg.ispc_server_id,
                "default_mailserver": self.cfg.mail_server_id,
                "default_dnsserver": self.cfg.ispc_server_id,
                # ISPConfig 3.2 : serveurs permis au client (le mail peut être sur un autre serveur).
                "web_servers": str(self.cfg.ispc_server_id),
                "db_servers": str(self.cfg.ispc_server_id),
                "mail_servers": str(self.cfg.mail_server_id),
                "dns_servers": str(self.cfg.ispc_server_id),
                "web_php_options": "no,fast-cgi,mod,php-fpm",
                "ssh_chroot": "no,jailkit",
                "limit_web_domain": 1,
                "limit_web_quota": max(config.DISQUE_GRATUIT_MO, config.DISQUE_PRO_MO),
                "limit_web_subdomain": 0,
                "limit_web_aliasdomain": 0,
                "limit_database": 1,
                "limit_database_quota": -1,
                "limit_ftp_user": 0,
                "limit_shell_user": 0,
                "limit_cron": 0,
                "limit_maildomain": 0,
                "limit_mailbox": 0,
                "limit_dns_zone": 0,
                "limit_client": 0,
                "limit_traffic_quota": -1,
                "parent_client_id": 0,
                "created_at": 0,
            }
            params = {**CLIENT_DEFAULTS, **params}
            if self.cfg.client_params_file:
                params.update(json.loads(Path(self.cfg.client_params_file).read_text(encoding="utf-8")))
            site.ispc_client_id = int(self.ispc.call("client_add", reseller_id=0, params=params))
        site.etapes.append("client")

    def _make_room(self, client_id: int) -> None:
        """Augmente de 1 les limites de sites et de bases d'un client existant (sauf illimité)."""
        self.raise_limits(client_id, {"limit_web_domain": 1, "limit_database": 1})

    def web(self, site: OnlineSite) -> dict:
        self.progress(f"Site web {site.domain} dans ISPConfig...")
        existing = self.ispc.web_domain_by_name(site.domain)
        if existing and int(existing["domain_id"]) != site.ispc_domain_id:
            # Site web d'un autre client ou créé hors de Youpi : on n'y touche pas.
            raise AddressTaken(f"Le site {site.domain} existe déjà dans ISPConfig. Choisissez une autre adresse.")
        if existing:
            site.ispc_domain_id = int(existing["domain_id"])
        else:
            site.ispc_domain_id = int(
                self.ispc.call(
                    "sites_web_domain_add",
                    client_id=site.ispc_client_id,
                    params=web_domain_params(self.cfg, site.domain),
                    readonly=False,
                )
            )
        site.etapes.append("web")
        return self.ispc.call("sites_web_domain_get", primary_id=site.ispc_domain_id)

    def database(self, site: OnlineSite) -> None:
        self.progress("Base de données MySQL...")
        site.db_name = site.db_name or f"c{site.ispc_client_id}wp{site.ispc_domain_id}"
        site.db_user = site.db_user or f"c{site.ispc_client_id}u{site.ispc_domain_id}"
        if "database" in site.etapes:
            return
        site.db_password = site.db_password or password()
        user_id = self.ispc.call(
            "sites_database_user_add",
            client_id=site.ispc_client_id,
            params={
                "server_id": self.cfg.ispc_server_id,
                "database_user": site.db_user,
                "database_password": site.db_password,
            },
        )
        self.ispc.call(
            "sites_database_add",
            client_id=site.ispc_client_id,
            params={
                "server_id": self.cfg.ispc_server_id,
                "parent_domain_id": site.ispc_domain_id,
                "type": "mysql",
                "database_name": site.db_name,
                "database_name_prefix": "",
                "database_user_id": int(user_id),
                "database_ro_user_id": 0,
                "database_charset": "utf8mb4",
                "remote_access": "n",
                "remote_ips": "",
                "backup_interval": "none",
                "backup_copies": 1,
                "active": "y",
            },
        )
        site.etapes.append("database")

    # 3. WordPress
    @staticmethod
    def _find_php(shell: Shell) -> str:
        """Premier PHP du serveur qui a l'extension mysqli (WordPress en a besoin)."""
        script = (
            "for p in php $(ls -r /usr/bin/php[0-9]* 2>/dev/null); do "
            "$p -r 'exit(extension_loaded(\"mysqli\") ? 0 : 1);' 2>/dev/null && command -v $p && exit 0; done; exit 1"
        )
        try:
            return shell.run(script, timeout=60).strip().splitlines()[-1]
        except (ProvisionError, IndexError) as err:
            raise ProvisionError(
                "Aucune version de PHP du serveur n'a l'extension mysqli. Installez-la "
                "(ex. apt install php8.2-mysql) ou indiquez le PHP à utiliser dans YOUPII_WP_PHP."
            ) from err

    def wp_command(self, shell: Shell, web: dict, commun: bool | None = None) -> str:
        """Commande WP-CLI lancée en tant qu'utilisateur du site (cœur commun ou WordPress du site)."""
        if commun is None:
            commun = self.uses_shared_core(shell, web)
        if commun:
            return wp_commun.wp_cli(web, self.cfg.wp_php or self._find_php(shell))
        q = shlex.quote
        docroot = web["document_root"].rstrip("/") + "/web"
        # HOME et cache de WP-CLI dans le dossier tmp du site (créé par ISPConfig, propre à
        # l'utilisateur du site) plutôt que /tmp partagé entre tous les sites.
        home = web["document_root"].rstrip("/") + "/tmp"
        php = self.cfg.wp_php or self._find_php(shell)
        return (f"sudo -u {q(web['system_user'])} -- env HOME={q(home)} WP_CLI_CACHE_DIR={q(home + '/.wp-cli/cache')} "
                f"{q(php)} /usr/local/bin/wp --path={q(docroot)}")

    @staticmethod
    def _exists(shell: Shell, path: str) -> bool:
        try:
            shell.run(f"test -f {shlex.quote(path)}", timeout=30)
            return True
        except ProvisionError:
            return False

    def uses_shared_core(self, shell: Shell, web: dict) -> bool:
        """Le site utilise le cœur commun ? Un site déjà installé garde sa forme ; un nouveau
        site suit YOUPII_WP_COMMUN."""
        base = web["document_root"].rstrip("/")
        if self._exists(shell, base + "/private/wp-config.php"):
            return True
        if self._exists(shell, base + "/web/wp-config.php"):
            return False
        return config.WP_COMMUN

    def shared_core_vhost(self, site: "OnlineSite", web: dict) -> dict:
        """Directives Apache et open_basedir du site pour le cœur commun (ISPConfig les applique
        en une minute environ). Ne réécrit le site que si quelque chose change."""
        directives = wp_commun.merge_directives(web.get("apache_directives", ""), wp_commun.apache_directives(web))
        basedir = wp_commun.merge_open_basedir(web.get("php_open_basedir", ""))
        if directives == web.get("apache_directives") and basedir == web.get("php_open_basedir"):
            return web
        params = {k: v for k, v in web.items() if k not in WEB_READONLY}
        params.update(apache_directives=directives, php_open_basedir=basedir)
        self.ispc.call("sites_web_domain_update", client_id=site.ispc_client_id,
                       primary_id=site.ispc_domain_id, params=params)
        return {**web, "apache_directives": directives, "php_open_basedir": basedir}

    def _server_limits(self, shell: Shell, site: OnlineSite, wp: str, config_file: str = "") -> None:
        """Tâches WordPress par cron système et plafond de connexions à la base.
        Ne bloque pas la mise en ligne : en cas d'échec, simple avertissement."""
        try:
            # Le cron système (installé une fois par deploy/preparer-serveur.sh) remplace WP-Cron.
            shell.run("test -x /usr/local/bin/youpi-wpcron && test -f /etc/cron.d/youpi-wpcron")
            where = f" --config-file={shlex.quote(config_file)}" if config_file else ""
            shell.run(f"{wp} config set DISABLE_WP_CRON true --raw --type=constant{where}")
        except ProvisionError as err:
            self.progress(f"Attention : tâches planifiées de WordPress non réglées ({err}).")
        limit = config.DB_CONNEXIONS_MAX
        if limit > 0 and site.db_user and DB_USER.match(site.db_user):
            # Requêtes écrites par MariaDB elle-même (QUOTE) : aucun hôte ne passe par le shell.
            u = site.db_user
            sql = (f"SELECT CONCAT('ALTER USER ', QUOTE(User), '@', QUOTE(Host), "
                   f"' WITH MAX_USER_CONNECTIONS {int(limit)};') FROM mysql.user WHERE User='{u}'")
            script = f"mysql -NBe {shlex.quote(sql)} | mysql"
            try:
                shell.run(script, timeout=60)
            except ProvisionError as err:
                self.progress(f"Attention : limite de connexions de la base non posée ({err}).")

    def apply_offer_limits(self, site: OnlineSite, pro: bool) -> None:
        """Remet les plafonds du site (PHP, disque) selon l'offre (ex. passage en Pro)."""
        web = self.ispc.call("sites_web_domain_get", primary_id=site.ispc_domain_id)
        params = {k: v for k, v in web.items() if k not in WEB_READONLY}
        params.update(php_limits(pro, web.get("custom_php_ini", "")))
        quota = config.DISQUE_PRO_MO if pro else config.DISQUE_GRATUIT_MO
        params["hd_quota"] = quota
        params["disable_symlinknotowner"] = "y"
        self._at_least(site.ispc_client_id, "limit_web_quota", quota)
        self.ispc.call("sites_web_domain_update", client_id=site.ispc_client_id,
                       primary_id=site.ispc_domain_id, params=params)

    def _at_least(self, client_id: int, key: str, minimum: int) -> None:
        """Porte une limite du client à au moins cette valeur (sauf illimitée, -1)."""
        record = self.ispc.call("client_get", client_id=client_id)
        value = int(record.get(key, 0) or 0)
        if value < 0 or value >= minimum:
            return
        params = {k: v for k, v in record.items() if k != "password"}
        params[key] = minimum
        self.ispc.call("client_update", client_id=client_id,
                       reseller_id=int(record.get("parent_client_id") or 0), params=params)

    def raise_limits(self, client_id: int, deltas: dict) -> None:
        """Augmente des limites d'un client ISPConfig (sauf illimitées, -1)."""
        record = self.ispc.call("client_get", client_id=client_id)
        changes = {}
        for key, delta in deltas.items():
            value = int(record.get(key, 0) or 0)
            if value >= 0:
                changes[key] = value + delta
        if not changes:
            return
        params = {k: v for k, v in record.items() if k != "password"}  # sinon le mot de passe serait re-haché
        params.update(changes)
        self.ispc.call("client_update", client_id=client_id,
                       reseller_id=int(record.get("parent_client_id") or 0), params=params)

    def wordpress(self, site: OnlineSite, web: dict, title: str, admin_email: str, theme_zip: str,
                  lang: str = "fr") -> None:
        self.progress("Installation de WordPress sur le serveur..." if "wordpress" not in site.etapes
                      else "Mise à jour du thème du site...")
        shell = self.shell_factory()
        docroot = web["document_root"].rstrip("/") + "/web"
        owner = f"{web['system_user']}:{web['system_group']}"
        q = shlex.quote
        home = web["document_root"].rstrip("/") + "/tmp"
        user = q(web["system_user"])
        try:
            # ISPConfig crée le dossier du site et la base par tâche planifiée (environ une minute).
            self._retry(lambda: shell.run(f"test -d {q(docroot)}", timeout=30), "Le dossier du site n'a pas été créé par ISPConfig")
            shell.run(f"mkdir -p {q(home)} && chown {q(owner)} {q(home)}")
            try:
                shell.run("test -x /usr/local/bin/wp", timeout=30)
            except ProvisionError as err:
                raise ProvisionError("WP-CLI absent du serveur : lancer deploy/preparer-serveur.sh (une fois, en root)") from err
            commun = self.uses_shared_core(shell, web)
            site_config = wp_commun.config_path(web) if commun else docroot + "/wp-config.php"
            if commun:
                if not self._exists(shell, wp_commun.coeur(web.get("domain", "")) + "/wp-load.php"):
                    raise ProvisionError("Cœur WordPress commun absent du serveur : lancer deploy/preparer-serveur.sh "
                                         "(une fois, en root)")
                web = self.shared_core_vhost(site, web)
                # wp-content du site, fichiers d'entrée et .htaccess : écrits par l'utilisateur du
                # site, à chaque mise en ligne (un changement de lien pilote/courant suit).
                content = docroot + "/wp-content"
                shell.run(f"sudo -u {user} -- mkdir -p " + " ".join(
                    q(f"{content}/{d}") for d in ("themes", "plugins", "uploads", "languages")))
                for name in wp_commun.ENTREES:
                    shell.run(f"sudo -u {user} -- sh -c {q('cat > ' + q(docroot + '/' + name))}",
                              stdin=wp_commun.entree(name, web.get("domain", "")))
            wp = self.wp_command(shell, web, commun)
            locale = LOCALES_WP.get(lang, "fr_FR")
            installed = "wordpress" in site.etapes
            if not installed:
                try:
                    shell.run(f"{wp} core is-installed", timeout=60)
                    installed = True
                except ProvisionError:
                    pass
            if not installed:
                # Page par défaut d'ISPConfig à retirer avant de télécharger WordPress.
                shell.run(f"rm -f {q(docroot)}/index.html {q(docroot)}/standard_index.html")
            if not installed and commun:
                # Configuration du site (mot de passe de la base compris) par l'entrée standard,
                # dans private/ : hors du dossier web, lisible par le site seul.
                shell.run(f"sudo -u {user} -- sh -c {q('umask 077 && cat > ' + q(site_config))}",
                          stdin=wp_commun.site_config(web, site.db_name, site.db_user, site.db_password,
                                                      WP_CONFIG_EXTRA))
            elif not installed:
                # Archive .tar.gz officielle, déjà dans la langue du site, extraite avec tar :
                # pas besoin de l'extension PHP zip. Archive anglaise si la traduite est indisponible.
                tarball = WP_TARBALLS.get(locale, WP_TARBALL)
                fetch = f"(curl -fsSL {tarball} || curl -fsSL {WP_TARBALLS['en_US']})"
                shell.run(
                    f"sudo -u {user} -- sh -c {q(f'{fetch} | tar -xz -C {q(docroot)} --strip-components=1')}",
                    timeout=600,
                )
                # Mot de passe de la base : écrit ensuite depuis l'entrée standard, jamais en argument.
                shell.run(
                    f"printf '%s\\n' {q(WP_CONFIG_EXTRA)} | {wp} config create --dbname={q(site.db_name)} "
                    f"--dbuser={q(site.db_user)} --dbpass={DBPASS_MARK} --dbhost=localhost "
                    f"--locale={locale} --force --skip-check --extra-php"
                )
                shell.run(f"sudo -u {q(web['system_user'])} -- php -r {q(SET_DBPASS_PHP)} "
                          f"{q(docroot + '/wp-config.php')}", stdin=site.db_password + "\n")
            if not installed:
                site.wp_admin_user = site.wp_admin_user or "admin-" + secrets.token_hex(3)
                site.wp_admin_password = site.wp_admin_password or password()
                install = (
                    f"{wp} core install --url={q(site.url)} --title={q(title)} "
                    f"--admin_user={q(site.wp_admin_user)} --admin_email={q(admin_email)} --skip-email "
                    # WP-CLI lit le mot de passe sur l'entrée standard et réaffiche la commande
                    # complète : sa sortie est jetée, les erreurs restent sur stderr.
                    f"--prompt=admin_password > /dev/null"
                )
                # La base peut arriver quelques instants après le dossier.
                self._retry(lambda: shell.run(install, timeout=300, stdin=site.wp_admin_password + "\n"), "La base de données n'est pas prête",
                            only_if="database connection")
                shell.run(f"{wp} rewrite structure '/%postname%/'")
                # Extensions d'exemple livrées avec WordPress, inutiles ici.
                shell.run(f"{wp} plugin delete akismet hello || true")
                shell.run(f"{wp} option update blog_public 1")
            # Langue de WordPress (administration, dates) : déjà bonne avec l'archive traduite ;
            # utile si le client a changé de langue ou si l'archive anglaise a servi de secours.
            if "wordpress" in site.etapes or locale != "en_US":
                shell.run(f"({wp} language core install {locale} || true) && {wp} site switch-language {locale}",
                          timeout=300)
            # WP-CLI n'écrit pas le .htaccess : sans lui, Apache renvoie 404 sur les pages et l'API.
            htaccess = q(docroot + "/.htaccess")
            shell.run(f"sudo -u {q(web['system_user'])} -- sh -c {q(f'test -f {htaccess} || printf %s {q(HTACCESS)} > {htaccess}')}")
            remote_zip = f"/tmp/youpii-theme-{secrets.token_hex(4)}.zip"
            shell.upload(theme_zip, remote_zip)
            shell.run(f"chown {q(owner)} {remote_zip} && {wp} theme install {remote_zip} --force --activate; rm -f {remote_zip}")
            # Le plugin d'administration est livré avec le backend : paquet déterministe,
            # transfert temporaire, installation WP-CLI sous l'identité du site et vérification.
            with tempfile.TemporaryDirectory(prefix="youpii-admin-plugin-") as temp_dir:
                plugin_zip = Path(temp_dir) / "youpii-admin.zip"
                plugin_version, plugin_digest = build_admin_plugin_archive(plugin_zip)
                remote_plugin = f"/tmp/youpii-admin-{plugin_digest[:16]}.zip"
                try:
                    shell.upload(str(plugin_zip), remote_plugin)
                    shell.run(f"chown {q(owner)} {q(remote_plugin)}")
                    shell.run(f"{wp} plugin install {q(remote_plugin)} --force --activate", timeout=300)
                    shell.run(f"{wp} plugin is-active youpii-admin", timeout=60)
                    log.info("Plugin Youpii admin %s installé/actualisé pour %s (sha256=%s)",
                             plugin_version, site.url, plugin_digest)
                except ProvisionError as err:
                    raise ProvisionError(
                        f"Installation/mise à jour du plugin Youpii admin impossible pour {site.url} : {err}"
                    ) from err
                finally:
                    try:
                        shell.run(f"rm -f {q(remote_plugin)}")
                    except ProvisionError:
                        log.exception("Impossible de supprimer l'archive temporaire du plugin Youpii admin (%s)",
                                      remote_plugin)
            # Vidage du cache Cloudflare quand le client modifie son site dans l'admin :
            # le thème appelle Youpi (sur le VPS même), avec une signature par clé du site.
            site.purge_secret = site.purge_secret or secrets.token_urlsafe(32)
            site.admin_secret = site.admin_secret or secrets.token_urlsafe(32)
            purge_url = f"{config.PURGE_URL.rstrip('/')}/api/purge/{site_id_of(site)}" if config.PURGE_URL else ""
            shell.run(f"{wp} option update youpii_purge_url {q(purge_url)} --autoload=no")
            # Clé lue sur l'entrée standard (pas d'argument visible dans la liste des processus).
            shell.run(f"{wp} option update youpii_purge_key --autoload=no", stdin=site.purge_secret)
            # Secret SSO séparé : authentifie les demandes serveur-à-serveur du plugin admin.
            shell.run(f"{wp} option update youpii_admin_secret --autoload=no", stdin=site.admin_secret)
            shell.run(f"{wp} option update youpii_site_id {q(site_id_of(site))} --autoload=no")
            sso_api_url = f"{config.PURGE_URL.rstrip('/')}/api/wordpress/sso/issue"
            shell.run(f"{wp} option update youpii_sso_api_url {q(sso_api_url)} --autoload=no")
            shell.run(f"{wp} option update youpii_chat_url {q(config.CHAT_URL)} --autoload=no")
            # wp-config.php (mot de passe de la base) lisible par le site seul, pas par Apache.
            # Fait par l'utilisateur du site : un lien symbolique posé par le client ne mène nulle part.
            shell.run(f"sudo -u {q(web['system_user'])} -- chmod 600 {q(site_config)}")
            self._server_limits(shell, site, wp, site_config if commun else "")
            if not site.wp_app_password:
                site.wp_app_password = shell.run(
                    f"{wp} user application-password create {q(site.wp_admin_user)} youpii --porcelain"
                ).strip()
        finally:
            close = getattr(shell, "close", None)
            if close:
                close()
        if "wordpress" not in site.etapes:
            site.etapes.append("wordpress")

    def _retry(self, action: Callable[[], object], message: str, attempts: int = 30, delay: float = 10,
               only_if: str = ""):
        """Réessaie tant que l'erreur contient `only_if` (toute erreur si vide)."""
        for i in range(attempts):
            try:
                return action()
            except ProvisionError as err:
                if only_if and only_if.lower() not in str(err).lower():
                    raise
                if i == attempts - 1:
                    raise ProvisionError(f"{message} après {int(attempts * delay / 60)} minutes : {err}") from err
                self.sleep(delay)

    def run(self, brief, site: OnlineSite, theme_zip: str) -> OnlineSite:
        """Enchaîne toutes les étapes. Les étapes déjà faites (site.etapes) sont reprises sans doublon."""
        if not site.email_compte:  # règle de Christian : rien n'est publié sans e-mail vérifié
            raise ProvisionError("adresse e-mail du client non vérifiée : publication refusée")
        try:
            if "dns" not in site.etapes:
                self.dns(site)
            on_base = site.domain.endswith("." + self.cfg.domaine)
            strict = config.SSL_MODE == "strict" and on_base
            if on_base:
                if not strict:
                    self.ssl_rule(site)  # à chaque fois : la règle a pu être ajoutée après coup
                self.cache_rules(site)
            if "client" not in site.etapes:
                self.client(site, brief)
            web = self.web(site) if "web" not in site.etapes else self.ispc.call(
                "sites_web_domain_get", primary_id=site.ispc_domain_id
            )
            if strict:
                # Certificat posé AVANT de passer le site en « strict » chez Cloudflare.
                web = self.origin_ssl(site, web)
                self.ssl_rule(site, "strict")
            self.database(site)
            # À chaque fois : WordPress est installé une seule fois, mais le thème Youpi est
            # remplacé par la version courante pour que les sites existants en profitent.
            email = site.email_compte
            self.wordpress(site, web, brief.nom, email, theme_zip, getattr(brief, "langue", "fr"))
        finally:
            try:
                self.ispc.logout()
            except ProvisionError:
                pass
        return site


def origin_cert(cf: Cloudflare, domain: str) -> tuple[str, str]:
    """Certificat d'origine pour « domain » et « *.domain », gardé sur le disque de Youpi
    (dossier ssl/, lisible par Youpi seulement) : un seul certificat sert tous les
    sous-domaines du domaine de base."""
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", domain):
        raise ProvisionError(f"domaine invalide pour le certificat : {domain!r}")
    folder = Path(config.VERSIONS_DIR).resolve().parent / "ssl"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    crt, key = folder / f"{domain}.crt", folder / f"{domain}.key"
    if crt.exists() and key.exists():
        return crt.read_text(encoding="utf-8"), key.read_text(encoding="utf-8")
    cert, pem = cf.origin_certificate([domain, f"*.{domain}"])
    for path, text in ((key, pem), (crt, cert)):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(path)
    return cert, pem


def ssl_params(domain: str, cert: str, key: str) -> dict:
    """Champs ISPConfig d'un site en HTTPS avec un certificat fourni (pas Let's Encrypt)."""
    return {"ssl": "y", "ssl_letsencrypt": "n", "ssl_domain": domain, "ssl_cert": cert, "ssl_key": key,
            "ssl_bundle": "", "ssl_action": "save"}


def site_id_of(site: OnlineSite) -> str:
    """Identifiant Youpi du site (dossier des versions), gardé dans l'état en ligne."""
    return site.site_id or site.domain.split(".", 1)[0]


def purge_site(site: OnlineSite, cfg: "ProvisionConfig", cf: Cloudflare | None = None) -> None:
    """Vide le cache Cloudflare d'un site (sous-domaine, ou domaine propre et www)."""
    cf = cf or Cloudflare(cfg.cf_token, cfg.cf_zone_id)
    if site.domain.endswith("." + cfg.domaine):
        cf.purge_hosts([site.domain])
        return
    zone = cf.zone_for(site.domain)
    if zone:
        zone.purge_hosts([site.domain, "www." + site.domain])


def new_site(slug: str, domaine: str) -> OnlineSite:
    domain = f"{slug}.{domaine}"
    return OnlineSite(url=f"https://{domain}", domain=domain, ispc_username=slug.replace("-", "")[:20])
