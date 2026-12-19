"""Liste blanche des commandes que Youpi envoie au serveur par SSH (en root).

Module sans dépendance : il sert aussi de commande forcée côté serveur
(deploy/youpi-ssh-garde, « command= » dans authorized_keys), pour qu'une clé SSH volée dans le
conteneur ne permette rien d'autre que ces actions.
"""

from __future__ import annotations

import os
import re
import shlex
import sys

# Youpi n'agit sur le serveur que pour les sites de ses clients : chaque commande envoyée par
# SSH (en root) est vérifiée avant l'envoi. Tout ce qui tourne en root est limité aux formes
# ci-dessous ; le reste passe par « sudo -u webN » (l'utilisateur du site, sans droit ailleurs).

_SITE_DIR = r"/var/www/clients/client\d+/web\d+"
_ROOT_SEGMENTS = [re.compile(x) for x in (
    rf"test -d {_SITE_DIR}/web",
    r"test -x /usr/local/bin/(wp|youpi-wpcron)",
    r"test -f /etc/cron\.d/youpi-wpcron",
    # Forme du site (cœur WordPress commun ou WordPress du site) et présence du cœur : lecture seule.
    rf"test -f {_SITE_DIR}/(private|web)/wp-config\.php",
    r"test -f /[A-Za-z0-9._/-]+/current(-pilote)?/wp-load\.php",
    rf"mkdir -p {_SITE_DIR}/tmp",
    rf"chown web\d+:client\d+ ({_SITE_DIR}/tmp|/tmp/youpii-theme-[0-9a-f]+\.zip|/tmp/youpii-admin-[0-9a-f]{16}\.zip)",
    rf"rm -f ({_SITE_DIR}/web/(index|standard_index)\.html ?)+",
    r"rm -f /tmp/youpii-theme-[0-9a-f]+\.zip",
    r"rm -f /tmp/youpii-admin-[0-9a-f]{16}\.zip",
    r"true",
)]
_WHOLE_COMMANDS = [re.compile(x, re.S) for x in (
    # Recherche du PHP qui a mysqli (lecture seule).
    r"for p in php \$\(ls -r /usr/bin/php\[0-9\]\* 2>/dev/null\); do \$p -r 'exit\(extension_loaded\(\"mysqli\"\) "
    r"\? 0 : 1\);' 2>/dev/null && command -v \$p && exit 0; done; exit 1",
    # Plafond de connexions de l'utilisateur de la base du site.
    r"mysql -NBe 'SELECT CONCAT\('\"'\"'ALTER USER '\"'\"', QUOTE\(User\), '\"'\"'@'\"'\"', QUOTE\(Host\), "
    r"'\"'\"' WITH MAX_USER_CONNECTIONS \d+;'\"'\"'\) FROM mysql\.user WHERE User='\"'\"'[a-z0-9_]{1,32}'\"'\"'' \| mysql",
)]


def _unquoted_newline(command: str) -> bool:
    """Un saut de ligne (ou retour chariot) hors guillemets, selon les règles du shell POSIX ?"""
    quote = ""
    i = 0
    while i < len(command):
        c = command[i]
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\":
            if i + 1 < len(command) and command[i + 1] in "\n\r":
                return True  # continuation de ligne : refusée par prudence
            i += 2
            continue
        elif quote == '"':
            if c == '"':
                quote = ""
        elif c in "'\"":
            quote = c
        elif c in "\n\r":
            return True
        i += 1
    return False


def command_allowed(command: str) -> bool:
    """La commande ne fait que des actions permises (voir ci-dessus) ?"""
    if any(p.fullmatch(command) for p in _WHOLE_COMMANDS):
        return True
    if "\x00" in command or _unquoted_newline(command):
        return False  # un saut de ligne hors guillemets sépare deux commandes pour le shell, pas pour shlex
    if "$(" in command or "`" in command:
        return False  # substitution de commande : exécutée par le shell root avant sudo
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return False
    segments, current = [], []
    skip = False
    for i, tok in enumerate(tokens):
        if skip:
            skip = False
            continue
        if tok == ">" and tokens[i + 1:i + 2] == ["/dev/null"]:
            skip = True  # sortie jetée : seule redirection permise
            continue
        if tok in (";", "&&", "||", "|"):
            segments.append(current)
            current = []
        elif tok in ("(", ")"):
            continue
        elif set(tok) <= set(";&|()<>"):
            return False  # opérateur inattendu (&, redirection >, ;; ...)
        else:
            current.append(tok)
    segments.append(current)
    for i, seg in enumerate(segments):
        if not seg:
            return False
        if len(seg) >= 4 and seg[0] == "sudo" and seg[1] == "-u" and re.fullmatch(r"web\d+", seg[2]) and seg[3] == "--":
            continue  # tourne avec les droits du site seulement
        if seg[0] == "printf" and len(seg) == 3 and seg[1] == "%s\\n" and i + 1 < len(segments) \
                and segments[i + 1][:2] == ["sudo", "-u"]:
            continue  # texte passé à WP-CLI (wp-config.php)
        if any(p.fullmatch(" ".join(seg)) for p in _ROOT_SEGMENTS):
            continue
        return False
    return True



# Transfert du thème (SFTP) : demandé comme sous-système, vu ici sous ces noms.
SFTP = ("internal-sftp", "/usr/lib/openssh/sftp-server", "/usr/lib/sftp-server")
SFTP_USER = "youpi-depot"  # créé par deploy/preparer-serveur.sh


def main() -> None:
    """Commande forcée côté serveur : exécute la commande demandée seulement si elle est permise."""
    command = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    if command in SFTP:
        # Jamais de SFTP en root (il lirait ou écrirait n'importe quel fichier) : utilisateur
        # système youpi-depot, sans shell ni droit ailleurs que dans /tmp.
        os.execv("/usr/bin/setpriv", ["/usr/bin/setpriv", f"--reuid={SFTP_USER}", "--regid=nogroup",
                                      "--clear-groups", "--reset-env", SFTP[1], "-d", "/tmp"])
        return
    if not command_allowed(command):
        sys.stderr.write("youpi-ssh-garde : commande refusée\n")
        import syslog

        syslog.syslog(syslog.LOG_WARNING, "youpi-ssh-garde: commande refusee: " + command[:300])
        sys.exit(126)
    os.execv("/bin/sh", ["/bin/sh", "-c", command])


if __name__ == "__main__":
    main()
