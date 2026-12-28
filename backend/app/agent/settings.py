"""Réglages de l'agent, lus dans l'environnement.

Dans l'archive, ce fichier prend la place de `app/core/config.py` : le code de
relevé partagé avec le serveur y trouve les mêmes noms (voir bundle.py).
"""
from __future__ import annotations

import os
from pathlib import Path

os.umask(0o077)


def _number(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    if not value.isdigit():
        raise SystemExit(f"{name} : nombre attendu")
    return int(value)


class Settings:
    # Identité, éléments à surveiller et relevés en attente.
    DATA_DIR = Path(os.environ.get("HIDS_AGENT_DIR") or "/var/lib/hids-agent")
    LOG_DIR = DATA_DIR
    # Dans un conteneur : où la machine est montée (voir hostfs.py).
    HOST_ROOT = os.environ.get("HIDS_HOST_ROOT", "")
    HOST_NAME = os.environ.get("HIDS_HOST_NAME", "")
    MAX_FOLDER_ENTRIES = _number("HIDS_MAX_FOLDER_ENTRIES", 200_000)
    MAX_FILE_MB = _number("HIDS_MAX_FILE_MB", 0)
    # Au-delà, les plus anciens relevés en attente sont effacés, et le serveur le voit.
    SPOOL_MAX_MB = _number("HIDS_AGENT_SPOOL_MB", 100)
    # Dossiers suivis en temps réel. 0 : analyses périodiques seulement.
    MAX_WATCHES = _number("HIDS_AGENT_MAX_WATCHES", 8000)
    # Demandé par audit_key.py, dont l'agent n'utilise pas les sceaux.
    AUDIT_KEY = ""


settings = Settings()
