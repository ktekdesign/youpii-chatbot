"""Garde SSH : les sauts de ligne non permis (séparateurs de commandes pour le shell)."""
from youpii.garde_ssh import command_allowed


def test_saut_de_ligne_refuse():
    assert command_allowed("sudo -u web1 -- true")
    assert not command_allowed("sudo -u web1 -- true\nrm -rf /")
    assert not command_allowed("true\r\nid")
    assert not command_allowed("sudo -u web1 -- wp option get home\n")


def test_saut_de_ligne_entre_guillemets_permis():
    assert command_allowed("sudo -u web1 -- sh -c 'printf %s \"a\nb\" > x'")
    assert command_allowed("sudo -u web1 -- printf %s 'ligne1\nligne2'")
    assert not command_allowed("sudo -u web1 -- printf %s 'a'\nid")
    assert not command_allowed("sudo -u web1 -- true \\\nid")
