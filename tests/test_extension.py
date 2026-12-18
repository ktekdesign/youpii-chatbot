import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.skipif(not shutil.which("php"), reason="PHP absent")
def test_contact_endpoint_with_wordpress_stubs():
    out = subprocess.run(["php", str(HERE / "php" / "contact_stub.php")], capture_output=True, text=True, check=True).stdout
    lines = out.splitlines()
    assert lines[0] == "303 https://site.test/contact/#yp-envoye"  # message valide
    assert lines[1] == "303 https://site.test/x/#yp-erreur"  # nom manquant, pas de redirection externe
    assert lines[2] == "303 https://site.test/contact/#yp-envoye"  # robot : faux succès, rien envoyé
    assert "2 mails" in out
    assert lines[-4] == "303 https://site.test/contact/#yp-erreur"  # limite atteinte
    # IP réelle du visiteur seulement si la requête vient de Cloudflare
    assert lines[-3:] == ["41.85.160.10", "41.85.160.10", "5.6.7.8"]


def test_theme_zip(tmp_path, monkeypatch):
    import zipfile

    from youpii.cli import main

    monkeypatch.chdir(tmp_path)
    main(["theme"])
    names = zipfile.ZipFile(tmp_path / "youpii-theme.zip").namelist()
    for name in ("style.css", "theme.json", "functions.php", "assets/youpii.css", "templates/page.html", "parts/header.html"):
        assert f"youpii/{name}" in names


def test_every_icon_has_css():
    from youpii.plan import ICONES

    css = (HERE.parent / "youpii" / "wordpress_theme" / "youpii" / "assets" / "youpii.css").read_text(encoding="utf-8")
    for name in ICONES:
        assert f".yp-i-{name}," in css


@pytest.mark.skipif(not shutil.which("php"), reason="PHP absent")
def test_theme_texts_follow_wordpress_language():
    def run(locale):
        return subprocess.run(["php", str(HERE / "php" / "locale_stub.php"), locale],
                              capture_output=True, text=True, check=True).stdout.strip()

    assert run("en_US") == "Chat on WhatsApp|Messages received"
    assert run("pt_PT") == "Escrever no WhatsApp|Mensagens recebidas"
    assert run("pt_BR") == "Fale no WhatsApp|Mensagens recebidas"
    assert run("fr_FR") == "Écrire sur WhatsApp|Messages reçus"
    assert run("de_DE") == "Écrire sur WhatsApp|Messages reçus"


@pytest.mark.skipif(not shutil.which("php"), reason="PHP absent")
def test_ads_pixels_in_theme():
    out = subprocess.run(["php", str(HERE / "php" / "suivi_stub.php")], capture_output=True, text=True, check=True).stdout
    lines = out.splitlines()
    assert '"meta_pixel":"123456789012345"' in lines[0] and '"google_analytics":"G-AB12CD34EF"' in lines[0]
    assert '"tiktok_pixel":""' in lines[0]  # injection refusée
    assert '"bandeau":false' in lines[1]  # case décochée dans l'admin
    assert lines[2] == "pas de cookie 0"  # aucun pixel : rien
    assert lines[3].startswith("yp_lead=yp") and lines[3].endswith(" 0")  # pas d'accord : rien côté serveur
    assert lines[4] == "https://graph.facebook.com/v26.0/123456789012345/events id email-hache ok"
    assert lines[5] == "https://business-api.tiktok.com/open_api/v1.3/event/track/ id email-hache ok"
    assert lines[6] == "youpii-suivi" and lines[7] == "sans jeton"


@pytest.mark.skipif(not shutil.which("node"), reason="Node absent")
def test_pixels_script_waits_for_consent_and_sends_lead(tmp_path):
    script = HERE.parent / "youpii" / "wordpress_theme" / "youpii" / "assets" / "suivi.js"
    harness = tmp_path / "run.js"
    harness.write_text(r"""
const fs = require('fs');
function run(config, stored, cookie) {
  const added = [], listeners = {}, calls = [];
  const document = {
    readyState: 'complete', cookie: cookie, head: { appendChild: s => added.push(s.src) },
    body: { appendChild: b => added.push('banner') },
    createElement: t => ({ tagName: t, setAttribute() {}, appendChild() {}, classList: { contains: () => false } }),
    addEventListener: (t, f) => { listeners[t] = f; },
  };
  const window = { YOUPII_SUIVI: config };
  const localStorage = { getItem: () => stored, setItem() {} };
  new Function('window', 'document', 'localStorage', fs.readFileSync(process.argv[2], 'utf8'))(window, document, localStorage);
  if (window.fbq) window.fbq.queue.forEach(a => calls.push(Array.from(a).slice(0, 2).join(':')));
  return { added, calls, cookie: document.cookie };
}
const cfg = { meta_pixel: '123456789012345', bandeau: true, textes: {} };
console.log(JSON.stringify([
  run(cfg, null, ''),
  run(cfg, 'oui', 'yp_lead=ypabc123def456'),
  run(Object.assign({}, cfg, { bandeau: false }), null, ''),
]));
""")
    import json
    out = json.loads(subprocess.run(["node", str(harness), str(script)], capture_output=True, text=True, check=True).stdout)
    assert out[0]["added"] == ["banner"] and out[0]["calls"] == []  # bandeau, rien de chargé
    assert "https://connect.facebook.net/en_US/fbevents.js" in out[1]["added"]
    assert out[1]["calls"] == ["init:123456789012345", "track:PageView", "track:Lead"]
    assert "Max-Age=0" in out[1]["cookie"]  # prospect compté une seule fois
    assert out[2]["calls"][:2] == ["init:123456789012345", "track:PageView"]  # sans bandeau : chargé d'office
