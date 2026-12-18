"""Bannière Cloudflare des sites gratuits : Worker, routes, hôtes exclus, affichage."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from youpii import banniere, config, offre, parcours

JS = Path(banniere.__file__).resolve().parent / "cloudflare" / "banniere.js"


class FakeCF:
    def __init__(self, routes=None):
        self.uploads, self.created, self.updated, self.deleted = [], [], [], []
        self.routes = routes or []

    def upload_worker(self, name, module, code, bindings):
        self.uploads.append((name, module, code, {b["name"]: b["text"] for b in bindings}))

    def worker_routes(self):
        return self.routes

    def ensure_worker_routes(self, routes):
        self.created.append(routes)

    def delete_worker_routes(self, patterns):
        self.deleted.append(patterns)

    def delete_worker(self, name):
        self.deleted.append(name)


def test_install_uploads_worker_and_excludes_reserved_and_pro_sites(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "VERSIONS_DIR", str(tmp_path))
    offre.set_formule("atelier", "payant", "2030-01-01")
    offre.update("atelier", ancien_domaine="atelier.youpihosting.com")
    (parcours.store("gratuit").dir / "en_ligne.json").write_text(json.dumps({"domain": "gratuit.youpihosting.com"}))
    offre.record_free("gratuit")
    cf = FakeCF()
    hosts = banniere.install(cf, "youpihosting.com")
    name, module, code, env = cf.uploads[0]
    assert name == "youpi-banniere" and module == "banniere.js" and "HTMLRewriter" in code
    assert env["YOUPI_URL"] == "https://chat.youpihosting.com" and env["JOURS"] == "30"
    excluded = env["EXCLUS"].split(",")
    assert {"chat.youpihosting.com", "webmail.youpihosting.com", "atelier.youpihosting.com"} <= set(excluded)
    assert "gratuit.youpihosting.com" not in excluded and hosts == excluded
    routes = cf.created[0]
    assert routes["*.youpihosting.com/*"] == "youpi-banniere"
    assert routes["*.youpihosting.com/wp-content/*"] is None and routes["*.youpihosting.com/wp-admin/*"] is None


def test_refresh_only_when_installed():
    cf = FakeCF()
    assert not banniere.refresh(cf, "youpihosting.com") and not cf.uploads
    cf = FakeCF([{"pattern": "*.youpihosting.com/*", "script": "youpi-banniere", "id": "1"}])
    assert banniere.refresh(cf, "youpihosting.com") and cf.uploads


@pytest.mark.skipif(not shutil.which("node"), reason="node absent")
def test_banner_text_follows_site_language():
    out = subprocess.run(["node", "--input-type=module", "-e",
                          f"import {{banniere}} from '{JS.as_uri()}';"
                          "console.log(JSON.stringify(['fr','en','pt','pt-BR'].map(l => banniere(l, 'https://chat.x.com', 30))))"],
                         capture_output=True, text=True, check=True).stdout
    fr, en, pt, br = json.loads(out)
    assert "créé gratuitement" in fr and "hébergé par Youpi" in fr and "langue=fr" in fr
    assert "created for free" in en and "alojado pelo Youpi" in pt and "langue=pt-BR" in br
    assert "display:none" in fr  # invisible tant que le script n'a pas vérifié le navigateur


def test_banner_shows_once_per_browser_until_closed(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    if not shutil.which("node"):
        pytest.skip("node absent")
    html = subprocess.run(["node", "--input-type=module", "-e",
                           f"import {{banniere}} from '{JS.as_uri()}'; console.log(banniere('fr', 'https://chat.x.com', 30))"],
                          capture_output=True, text=True, check=True).stdout
    page_file = tmp_path / "site.html"
    page_file.write_text(f"<!doctype html><html lang='fr'><body><p>Mon site</p>{html}</body></html>", encoding="utf-8")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.route("http://site.test/", lambda r: r.fulfill(body=page_file.read_text(encoding="utf-8"),
                                                             content_type="text/html"))
        page.goto("http://site.test/")
        banner = page.locator("#yp-banniere")
        assert banner.is_visible()
        assert page.evaluate("getComputedStyle(document.body).paddingBottom") != "0px"
        banner.locator("button").click()
        assert page.locator("#yp-banniere").count() == 0
        page.reload()
        assert not page.locator("#yp-banniere").is_visible()  # même navigateur : fermée
        fresh = browser.new_context().new_page()  # nouveau navigateur : de nouveau visible
        fresh.route("http://site.test/", lambda r: r.fulfill(body=page_file.read_text(encoding="utf-8"),
                                                              content_type="text/html"))
        fresh.goto("http://site.test/")
        assert fresh.locator("#yp-banniere").is_visible()
        browser.close()
