"""Publie un plan sur un site WordPress par l'API REST.

Authentification : un « mot de passe d'application » WordPress
(Comptes > Profil > Mots de passe d'application), envoyé en Basic Auth.
Le site doit utiliser un thème de blocs (ex. Twenty Twenty-Five).
"""

from __future__ import annotations

import json
import mimetypes
from dataclasses import dataclass
from pathlib import Path

import time

import httpx

from . import config
from .plan import SitePlan, is_remote, iter_images
from datetime import date

from .render import (fonts_for, global_styles, render_blog_template, render_footer, render_header, render_site,
                     seo_data, site_whatsapp)


class WordPressError(RuntimeError):
    pass


@dataclass
class PublishResult:
    pages: dict[str, int]  # slug -> identifiant WordPress
    front_page_id: int
    theme_active: bool = False


class WordPressClient:
    def __init__(self, base_url: str, user: str, app_password: str, http: httpx.Client | None = None):
        self.api = base_url.rstrip("/") + "/wp-json"
        self.http = http or httpx.Client(timeout=30)
        self.auth = (user, app_password.replace(" ", ""))

    retries = 6  # tentatives quand la réponse ne vient pas de WordPress
    retry_delay = 5.0

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        for attempt in range(self.retries):
            r = self.http.request(method, self.api + path, auth=self.auth, **kwargs)
            # Une page HTML (et non du JSON) en erreur vient d'un intermédiaire : réglage
            # Cloudflare pas encore propagé partout, serveur qui redémarre... On patiente.
            from_wordpress = "json" in r.headers.get("content-type", "")
            if r.status_code < 400 or from_wordpress or attempt == self.retries - 1:
                break
            time.sleep(self.retry_delay)
        if r.status_code >= 400:
            raise WordPressError(f"{method} {path} : HTTP {r.status_code} {r.text[:300]}")
        return r

    def upsert_page(self, slug: str, title: str, content: str, menu_order: int, excerpt: str = "") -> int:
        existing = self._request("GET", "/wp/v2/pages", params={"slug": slug, "status": "any", "context": "edit"}).json()
        body = {"slug": slug, "title": title, "content": content, "status": "publish", "menu_order": menu_order}
        if excerpt:  # description pour Google (meta description, écrite par le thème)
            body["excerpt"] = excerpt
        if existing:
            page_id = existing[0]["id"]
            self._request("POST", f"/wp/v2/pages/{page_id}", json=body)
            return page_id
        return self._request("POST", "/wp/v2/pages", json=body).json()["id"]

    def other_published_pages(self, keep: set[int]) -> list[tuple[int, str]]:
        """Pages publiées qui ne font pas partie du site généré (ex. une ancienne version)."""
        found, page = [], 1
        while True:
            r = self._request("GET", "/wp/v2/pages", params={"status": "publish", "per_page": 100, "page": page, "context": "edit"})
            items = r.json()
            found += [(p["id"], p["slug"]) for p in items if p["id"] not in keep]
            if len(items) < 100:
                return found
            page += 1

    def unpublish_page(self, page_id: int) -> None:
        """Passe une page en brouillon : elle disparaît du site mais reste récupérable."""
        self._request("POST", f"/wp/v2/pages/{page_id}", json={"status": "draft"})

    def set_site_settings(self, title: str, tagline: str, front_page_id: int, extra: dict | None = None) -> None:
        # Les réglages youpii_* n'existent que si le thème Youpi est actif ;
        # sinon WordPress les ignore.
        self._request(
            "POST",
            "/wp/v2/settings",
            json={
                "title": title,
                "description": tagline,
                "show_on_front": "page",
                "page_on_front": front_page_id,
                **(extra or {}),
            },
        )

    def active_theme(self) -> dict:
        themes = self._request("GET", "/wp/v2/themes", params={"status": "active"}).json()
        if not themes:
            raise WordPressError("aucun thème actif trouvé")
        return themes[0]

    def set_template_part(self, theme: str, slug: str, content: str) -> None:
        """Remplace une partie du thème (en-tête, pied de page) par le contenu généré."""
        self._request("POST", f"/wp/v2/template-parts/{theme}//{slug}", json={"content": content})

    def set_template(self, theme: str, slug: str, content: str) -> None:
        """Remplace un modèle du thème (ex. index : archives et recherche)."""
        self._request("POST", f"/wp/v2/templates/{theme}//{slug}", json={"content": content})

    def set_global_styles(self, styles: dict, theme: dict | None = None) -> None:
        theme = theme or self.active_theme()
        links = theme.get("_links", {}).get("wp:user-global-styles", [])
        if not links:
            raise WordPressError("le thème actif n'est pas un thème de blocs")
        styles_id = links[0]["href"].rstrip("/").rsplit("/", 1)[-1]
        self._request("POST", f"/wp/v2/global-styles/{styles_id}", json=styles)

    def upload_media(self, path: str, alt: str) -> str:
        """Envoie une photo locale dans la médiathèque et renvoie son URL publique."""
        file = Path(path)
        mime = mimetypes.guess_type(file.name)[0] or "image/jpeg"
        media = self._request(
            "POST",
            "/wp/v2/media",
            content=file.read_bytes(),
            headers={"Content-Disposition": f'attachment; filename="{file.name}"', "Content-Type": mime},
        ).json()
        if alt:
            self._request("POST", f"/wp/v2/media/{media['id']}", json={"alt_text": alt})
        return media["source_url"]

    def publish(self, plan: SitePlan, media_dir: str | Path | None = None) -> PublishResult:
        # Les photos téléchargées localement passent par la médiathèque WordPress. Seuls les
        # fichiers du dossier medias du site sont envoyés : le plan vient de l'IA, qu'un client
        # pourrait pousser à viser un autre fichier du serveur (mots de passe, autres sites).
        plan = plan.model_copy(deep=True)
        uploaded: dict[str, str] = {}
        root = Path(media_dir).resolve() if media_dir else None
        for img in iter_images(plan):
            if img.url and not is_remote(img.url):
                local = Path(img.url).resolve()
                if root is None or not local.is_relative_to(root) or not local.is_file():
                    img.url = ""
                    continue
                if img.url not in uploaded:
                    uploaded[img.url] = self.upload_media(img.url, img.alt)
                img.url = uploaded[img.url]
        contents = render_site(plan)
        ids = {
            page.slug: self.upsert_page(page.slug, page.titre, contents[page.slug], order, page.description)
            for order, page in enumerate(plan.pages)
        }
        extra = {
            "youpii_whatsapp": site_whatsapp(plan),
            "youpii_ambiance": plan.style.ambiance,
            "youpii_fonts": fonts_for(plan.style)["google"],
            "youpii_seo": json.dumps(seo_data(plan), ensure_ascii=False),
        }
        if plan.suivi.actif():
            # Pixels donnés dans le chat. Sans pixel dans le plan, on garde ceux que le client a
            # peut-être mis lui-même dans l'admin (Réglages > Publicité).
            extra["youpii_suivi"] = json.dumps({**plan.suivi.model_dump(), "bandeau": config.SUIVI_BANDEAU})
        emails = [s.email for p in plan.pages for s in p.sections if s.type == "contact" and s.email]
        if emails:
            extra["youpii_email_contact"] = emails[0]  # les messages du formulaire y arrivent
        self.set_site_settings(plan.nom, plan.slogan, ids["accueil"], extra)
        theme = self.active_theme()
        self.set_global_styles(global_styles(plan), theme)
        theme_active = theme.get("stylesheet") == "youpii"
        if theme_active:
            self.set_template_part("youpii", "header", render_header(plan))
            self.set_template_part("youpii", "footer", render_footer(plan, date.today().year))
            self.set_template("youpii", "index", render_blog_template(plan.langue))
        return PublishResult(pages=ids, front_page_id=ids["accueil"], theme_active=theme_active)
