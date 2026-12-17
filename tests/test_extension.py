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
    assert lines[-1] == "303 https://site.test/contact/#yp-erreur"  # limite atteinte


def test_extension_zip(tmp_path, monkeypatch):
    import zipfile

    from youpii.cli import main

    monkeypatch.chdir(tmp_path)
    main(["extension"])
    names = zipfile.ZipFile(tmp_path / "youpii-passerelle.zip").namelist()
    assert "youpii-passerelle/youpii-passerelle.php" in names and "youpii-passerelle/youpii.css" in names
