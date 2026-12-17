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
