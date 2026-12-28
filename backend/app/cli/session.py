"""Session du terminal : serveur, compte et jeton, dans un fichier lisible par son seul propriétaire.

Le mot de passe n'est jamais enregistré. Le jeton expire avec la session du
serveur (30 minutes par défaut).
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def path() -> Path:
    if os.environ.get("HIDS_CONFIG_DIR"):
        return Path(os.environ["HIDS_CONFIG_DIR"]) / "session.json"
    base = os.environ.get("APPDATA") if os.name == "nt" else os.environ.get("XDG_CONFIG_HOME")
    return Path(base or os.path.expanduser("~/.config")) / "hids" / "session.json"


def load() -> dict:
    try:
        known = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return known if isinstance(known, dict) and isinstance(known.get("server"), str) else {}


def save(known: dict) -> bool:
    """Faux si rien n'a pu être écrit, par exemple dans le conteneur : la session vit alors en mémoire."""
    target = path()
    temporary = target.with_name(f".session.{os.getpid()}")
    try:
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(known, out)
        os.replace(temporary, target)
    except OSError:
        return False
    return True


def clear() -> bool:
    try:
        path().unlink()
    except FileNotFoundError:
        return False
    return True
