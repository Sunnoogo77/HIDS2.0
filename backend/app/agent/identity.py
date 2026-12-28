"""Identité de l'agent et petits fichiers d'état."""
from __future__ import annotations

import json
import os
import platform
import socket
from pathlib import Path

from app.core import http_client
from app.core.config import settings
from app.integrity import hostfs

IDENTITY = "agent.json"
CA = "ca.pem"


class AgentError(Exception):
    """Problème à expliquer à l'administrateur."""


def write(name: str, value, durable: bool = True) -> None:
    """Remplace le fichier d'un coup : jamais de fichier à moitié écrit."""
    path = settings.DATA_DIR / name
    temporary = path.with_name(f".{name}.tmp")
    with open(temporary, "w", encoding="utf-8") as out:
        json.dump(value, out)
        if durable:
            out.flush()
            os.fsync(out.fileno())
    os.replace(temporary, path)


def read(name: str):
    try:
        return json.loads((settings.DATA_DIR / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:
        # Un fichier abîmé ne doit pas arrêter la surveillance : le serveur redonnera tout.
        return None


def load() -> dict | None:
    identity = read(IDENTITY)
    return identity if isinstance(identity, dict) and {"server", "id", "key"} <= identity.keys() else None


def check_server(url: str, allow_plaintext: bool) -> str:
    try:
        return http_client.check_server(url, allow_plaintext, "la clé de l'agent et la liste de vos fichiers")
    except http_client.BadServer as exc:
        raise AgentError(str(exc)) from exc


def host_name() -> str:
    return settings.HOST_NAME or hostfs.hostname() or socket.gethostname()


def describe_os() -> str:
    try:
        for line in Path(hostfs.real("/etc/os-release")).read_text(encoding="utf-8").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.partition("=")[2].strip("\"'")
    except (OSError, ValueError):
        pass
    return f"{platform.system()} {platform.release()}"
