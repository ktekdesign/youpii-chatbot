"""Bascule contrôlée youpi-ssh-garde → ssh_dispatcher (défaut OFF).

Quand --key-id est présent *et* le switch est actif, le forced-command exécute
ssh_dispatcher (JSON). Sinon : chemin legacy garde_ssh (inchangé).

Switch (root-only, hors confiance client SSH) :
- flag fichier : /etc/youpii/use-ssh-dispatcher (présence = ON)
- et/ou YOUPII_SSH_DISPATCHER_CUTOVER=1 dans /etc/youpii.env

Rollback : supprimer le flag et remettre l'env à 0/absent — garde_ssh reste intact.
Ne lève pas resolve_site ; ne neutralise pas garde_ssh de façon permanente.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Mapping

FLAG_PATH = Path("/etc/youpii/use-ssh-dispatcher")
ENV_FILE = Path("/etc/youpii.env")
ENV_NAME = "YOUPII_SSH_DISPATCHER_CUTOVER"

BACKEND_GARDE = "garde_ssh"
BACKEND_DISPATCHER = "dispatcher"

_ENV_LINE_RE = re.compile(
    rf"^\s*{re.escape(ENV_NAME)}\s*=\s*(?P<val>.*?)\s*$"
)


def _truthy(raw: str) -> bool:
    return raw.strip().strip("\"'").lower() in {"1", "true", "yes", "on"}


def env_file_cutover_enabled(env_file: Path = ENV_FILE) -> bool:
    """Lit uniquement YOUPII_SSH_DISPATCHER_CUTOVER dans un fichier root (dernière ligne gagne)."""
    try:
        text = env_file.read_text(encoding="utf-8")
    except OSError:
        return False
    enabled = False
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = _ENV_LINE_RE.match(line)
        if match:
            enabled = _truthy(match.group("val"))
    return enabled


def cutover_enabled(
    *,
    flag_path: Path | None = None,
    env_file: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """True si flag fichier présent ou env/file switch = 1.

    ``environ`` n'est consulté que pour les tests / outils hors forced-command ;
    le wrapper SSH ne doit pas faire confiance aux variables client.
    """
    flag = FLAG_PATH if flag_path is None else flag_path
    try:
        if flag.is_file():
            return True
    except OSError:
        pass

    ef = ENV_FILE if env_file is None else env_file
    if env_file_cutover_enabled(ef):
        return True

    if environ is not None:
        raw = environ.get(ENV_NAME, "")
        if _truthy(raw):
            return True
        # Absent de environ → ne pas retomber sur os.environ (évite fuite client).
        return False

    return False


def select_forced_backend(
    key_id: str,
    *,
    cutover: bool | None = None,
    flag_path: Path | None = None,
    env_file: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Sans key-id → toujours garde_ssh. Avec key-id + cutover → dispatcher."""
    if not (key_id or "").strip():
        return BACKEND_GARDE
    if cutover is None:
        cutover = cutover_enabled(
            flag_path=flag_path,
            env_file=env_file,
            environ=environ,
        )
    return BACKEND_DISPATCHER if cutover else BACKEND_GARDE


def main(argv: list[str] | None = None) -> int:
    """CLI pour le wrapper shell : imprime ``dispatcher`` ou ``garde_ssh``."""
    import argparse

    parser = argparse.ArgumentParser(description="SSH forced-command backend selector")
    parser.add_argument("--key-id", default="", help="opaque key-id from authorized_keys")
    parser.add_argument(
        "--flag-file",
        default=str(FLAG_PATH),
        help="presence enables cutover",
    )
    parser.add_argument(
        "--env-file",
        default=str(ENV_FILE),
        help="optional YOUPII_SSH_DISPATCHER_CUTOVER=1",
    )
    args = parser.parse_args(argv)
    backend = select_forced_backend(
        args.key_id,
        flag_path=Path(args.flag_file),
        env_file=Path(args.env_file),
        environ={},  # wrapper : ignore process env (client-untrusted)
    )
    print(backend)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
