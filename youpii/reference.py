"""Ce qu'on peut mesurer d'un site que le client aime : couleurs, polices, formes, capture d'écran.

Ces faits sont donnés à l'IA (avec la capture quand elle est possible) pour qu'elle traduise
le style du site en réglages Youpi (plan.Style). Les mesures viennent du HTML et des feuilles
de style ; la capture demande Playwright et Chromium (présents dans l'image Docker).
"""

from __future__ import annotations

import colorsys
import ipaddress
import logging
import re
import socket
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import httpx

from . import config

log = logging.getLogger("youpii.reference")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
MAX_BYTES = config.SITE_EXEMPLE_MAX_OCTETS
MAX_CSS_FILES = config.SITE_EXEMPLE_MAX_CSS


def is_public_url(url: str) -> bool:
    """Adresse web publique seulement : jamais le serveur lui-même ni le réseau interne
    (ISPConfig, Docker, métadonnées du fournisseur...). L'adresse vient du client."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.port not in (None, 80, 443):
        return False
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(ipaddress.ip_address(info[4][0]).is_global for info in infos)


def _peer_is_public(response: httpx.Response) -> bool:
    stream = response.extensions.get("network_stream")
    if stream is None:
        return True  # transport de test, sans réseau
    addr = stream.get_extra_info("server_addr")
    if not addr:
        return False
    try:
        return ipaddress.ip_address(addr[0]).is_global
    except ValueError:
        return False


def _ip_is_public(value: str | None) -> bool:
    try:
        return bool(value) and ipaddress.ip_address(value.strip("[]")).is_global
    except ValueError:
        return False


def _get(http: httpx.Client, url: str, max_redirects: int = 5) -> httpx.Response:
    """GET qui vérifie chaque redirection et coupe les réponses trop grosses."""
    for _ in range(max_redirects + 1):
        if not is_public_url(url):
            raise httpx.HTTPError(f"adresse non publique refusée : {url}")
        with http.stream("GET", url) as r:
            # Le nom a pu changer d'adresse entre le contrôle et la connexion (rebinding DNS) :
            # on vérifie l'adresse réellement jointe avant de lire quoi que ce soit.
            if not _peer_is_public(r):
                raise httpx.HTTPError(f"adresse non publique refusée (connexion) : {url}")
            if r.is_redirect and "location" in r.headers:
                url = urljoin(str(r.url), r.headers["location"])
                continue
            body = b""
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    break
            r._content = body[:MAX_BYTES]
            return r
    raise httpx.HTTPError("trop de redirections")


@dataclass
class ReferenceFacts:
    url: str
    title: str = ""
    theme_color: str = ""
    google_fonts: list[str] = field(default_factory=list)
    font_families: list[str] = field(default_factory=list)
    colors: list[str] = field(default_factory=list)  # couleurs vives les plus utilisées
    dark_colors: list[str] = field(default_factory=list)  # fonds foncés utilisés
    named_colors: dict[str, str] = field(default_factory=dict)  # variables CSS (--primary...)
    radius: str = ""  # « arrondis » ou « droits »
    uppercase_titles: bool = False
    screenshots: list[bytes] = field(default_factory=list)  # JPEG : haut de page, page entière

    def summary(self) -> str:
        lines = [f"Adresse : {self.url}"]
        if self.title:
            lines.append(f"Titre de la page : {self.title}")
        if self.theme_color:
            lines.append(f"Couleur de thème déclarée : {self.theme_color}")
        if self.named_colors:
            lines.append("Variables de couleur : " + ", ".join(f"{k}={v}" for k, v in list(self.named_colors.items())[:10]))
        if self.colors:
            lines.append("Couleurs vives les plus utilisées : " + ", ".join(self.colors))
        if self.dark_colors:
            lines.append("Couleurs foncées utilisées : " + ", ".join(self.dark_colors))
        if self.google_fonts:
            lines.append("Polices Google chargées : " + ", ".join(self.google_fonts))
        if self.font_families:
            lines.append("Polices déclarées dans le CSS : " + ", ".join(self.font_families))
        if self.radius:
            lines.append(f"Coins : plutôt {self.radius}")
        if self.uppercase_titles:
            lines.append("Titres ou menus en majuscules : oui")
        return "\n".join(lines)

    @property
    def empty(self) -> bool:
        return not (self.colors or self.google_fonts or self.font_families or self.screenshots)


# --- Mesures dans le HTML et le CSS ---------------------------------------------------------

HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
RGB = re.compile(r"rgba?\(\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})")
VAR_COLOR = re.compile(r"(--[\w-]*(?:primary|secondary|accent|brand|main|color|theme)[\w-]*)\s*:\s*(#[0-9a-fA-F]{3,6})\b", re.I)
FONT_FAMILY = re.compile(r"font-family\s*:\s*([^;}{]+)", re.I)
RADIUS = re.compile(r"border-radius\s*:\s*([\d.]+)(px|rem|em|%)", re.I)
GENERIC_FONTS = {"sans-serif", "serif", "monospace", "inherit", "initial", "system-ui", "cursive", "-apple-system",
                 "blinkmacsystemfont", "segoe ui", "arial", "helvetica", "helvetica neue", "times new roman",
                 "georgia", "dashicons", "fontawesome", "font awesome", "eicons", "var", "apple color emoji",
                 "segoe ui emoji", "segoe ui symbol", "noto color emoji", "unset", "revert"}


def _hex(value: str) -> str:
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    return "#" + value.upper()


def _hls(color: str) -> tuple[float, float, float]:
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(r, g, b)


def _is_vivid(color: str) -> bool:
    _, light, sat = _hls(color)
    return sat >= 0.25 and 0.18 <= light <= 0.85


def _is_dark(color: str) -> bool:
    return _hls(color)[1] < 0.18


def extract(url: str, html: str, css: list[str]) -> ReferenceFacts:
    facts = ReferenceFacts(url=url)
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    facts.title = re.sub(r"\s+", " ", m.group(1)).strip()[:120] if m else ""
    m = re.search(r'<meta[^>]+name=["\']theme-color["\'][^>]+content=["\'](#[0-9a-fA-F]{3,6})', html, re.I)
    facts.theme_color = _hex(m.group(1)) if m else ""

    styles = "\n".join(css + re.findall(r"<style[^>]*>(.*?)</style>", html, re.I | re.S))
    inline = " ".join(re.findall(r'style="([^"]*)"', html))
    text = styles + "\n" + inline

    families = re.findall(r"fonts\.googleapis\.com/css2?\?([^\"')\s>]+)", html + styles)
    google = []
    for query in families:
        for fam in re.findall(r"family=([^:&;]+)", query.replace("&amp;", "&")):
            name = fam.replace("+", " ").strip()
            if name and name not in google:
                google.append(name)
    facts.google_fonts = google[:6]

    counter: Counter = Counter()
    for decl in FONT_FAMILY.findall(text):
        first = decl.split(",")[0].strip().strip("'\"").strip()
        if first and first.lower() not in GENERIC_FONTS and not first.startswith("var("):
            counter[first] += 1
    facts.font_families = [f for f, _ in counter.most_common(5)]

    colors: Counter = Counter(_hex(c) for c in HEX.findall(text))
    for r, g, b in RGB.findall(text):
        if max(int(r), int(g), int(b)) <= 255:
            colors["#%02X%02X%02X" % (int(r), int(g), int(b))] += 1
    facts.colors = [c for c, _ in colors.most_common() if _is_vivid(c)][:8]
    facts.dark_colors = [c for c, _ in colors.most_common() if _is_dark(c) and c not in ("#000000",)][:4]
    facts.named_colors = {name: _hex(value) for name, value in VAR_COLOR.findall(styles)[:20]}

    radii = []
    for value, unit in RADIUS.findall(text):
        px = float(value) * (16 if unit in ("rem", "em") else 1)
        radii.append(px if unit != "%" else 50)
    if radii:
        facts.radius = "arrondis" if sum(r >= 10 for r in radii) >= len(radii) / 2 else "droits"
    facts.uppercase_titles = len(re.findall(r"text-transform\s*:\s*uppercase", text, re.I)) >= 3
    return facts


def fetch(url: str, http: httpx.Client | None = None) -> ReferenceFacts | None:
    """Télécharge la page et ses feuilles de style, puis mesure. None si le site ne répond pas."""
    if not re.match(r"^https?://", url):
        url = "https://" + url
    http = http or httpx.Client(timeout=15, follow_redirects=False, headers={"User-Agent": UA})
    try:
        r = _get(http, url)
        r.raise_for_status()
        html = r.text[:MAX_BYTES]
    except httpx.HTTPError as err:
        log.warning("site de référence inaccessible (%s) : %s", url, err)
        return None
    base = str(r.url)
    hrefs = re.findall(r'<link[^>]+rel=["\']?stylesheet["\']?[^>]*>', html, re.I)
    css_urls = []
    for tag in hrefs:
        m = re.search(r'href=["\']([^"\']+)', tag)
        if m and "fonts.googleapis.com" not in m.group(1):
            css_urls.append(urljoin(base, m.group(1).replace("&amp;", "&")))
    css = []
    for css_url in css_urls[:MAX_CSS_FILES]:
        if urlparse(css_url).scheme not in ("http", "https"):
            continue
        try:
            c = _get(http, css_url)
            if c.status_code == 200:
                css.append(c.text[:MAX_BYTES])
        except httpx.HTTPError:
            continue
    facts = extract(base, html, css)
    facts.screenshots = screenshots(base)
    return facts


def screenshots(url: str) -> list[bytes]:
    """Captures (haut de page, puis page entière limitée) si Playwright est installé."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return []
    shots = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
            try:
                page = browser.new_page(viewport={"width": 1366, "height": 860}, user_agent=UA)
                checked: dict[str, bool] = {}

                def guard(route):
                    # Chaque requête du navigateur (page, redirections, images...) doit viser Internet.
                    host = urlparse(route.request.url)
                    key = f"{host.scheme}://{host.netloc}"
                    if key not in checked:
                        checked[key] = host.scheme in ("data", "blob") or is_public_url(route.request.url)
                    route.continue_() if checked[key] else route.abort()

                page.route("**/*", guard)
                # Même contrôle après connexion (le navigateur résout les noms lui-même) :
                # une réponse venue d'une adresse non publique annule toute la capture.
                leaked: list[str] = []

                def check_peer(response):
                    if response.url.startswith(("data:", "blob:")):
                        return
                    try:
                        addr = response.server_addr()
                    except Exception:  # noqa: BLE001
                        addr = None
                    if addr and not _ip_is_public(addr.get("ipAddress")):
                        leaked.append(response.url)

                page.on("response", check_peer)
                page.goto(url, wait_until="domcontentloaded", timeout=25_000)
                page.wait_for_timeout(2500)  # polices, animations d'entrée
                shots.append(page.screenshot(type="jpeg", quality=70))
                height = min(page.evaluate("document.documentElement.scrollHeight"), 4200)
                for y in range(0, height, 700):  # fait apparaître les images chargées au défilement
                    page.evaluate(f"window.scrollTo(0,{y})")
                    page.wait_for_timeout(120)
                page.evaluate("window.scrollTo(0,0)")
                shots.append(page.screenshot(type="jpeg", quality=60, full_page=True,
                                             clip={"x": 0, "y": 0, "width": 1366, "height": height}))
            finally:
                browser.close()
            if leaked:
                log.warning("capture annulée : réponse d'une adresse non publique (%s)", leaked[0])
                return []
    except Exception as err:  # noqa: BLE001 - la capture est un plus, jamais bloquante
        log.warning("capture du site de référence impossible : %s", err)
        return []
    return shots
