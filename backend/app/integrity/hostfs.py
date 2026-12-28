"""Voir le système de fichiers de la machine depuis un conteneur.

La machine est montée en lecture seule sur HIDS_HOST_ROOT (/host dans l'image).
Partout ailleurs dans le code, un chemin est celui de la machine : c'est lui qui
est surveillé, affiché et exporté. Seul ce module le traduit.

Les liens sont suivis ici et non par le noyau : pour lui, un lien vers
/etc/shadow désigne le fichier du conteneur, pas celui de la machine.

Sans HIDS_HOST_ROOT, tout se comporte comme les fonctions de `os.path`.
"""
from __future__ import annotations  # l'agent tourne aussi avec Python 3.9

import os
import re
from pathlib import Path

from app.core.config import settings

MAX_LINKS = 40
MOUNTINFO = "/proc/self/mountinfo"


class NotMounted(OSError):
    """Le conteneur ne voit pas ce chemin : ne surtout pas conclure qu'il est absent."""


def root() -> str:
    """Racine de la machine vue du conteneur, ou "" si le HIDS tourne directement dessus."""
    return os.path.realpath(settings.HOST_ROOT) if settings.HOST_ROOT else ""


def _resolve(path: str, base: str, follow_last: bool) -> str:
    pending = [part for part in path.split("/") if part][::-1]
    current, links = base, 0
    while pending:
        part = pending.pop()
        if part == ".":
            continue
        if part == "..":
            # Comme pour un vrai « / », on ne remonte pas au-dessus de la racine.
            current = base if current == base else os.path.dirname(current)
            continue
        candidate = os.path.join(current, part)
        if (pending or follow_last) and links < MAX_LINKS:
            try:
                target = os.readlink(candidate)
            except OSError:
                pass  # pas un lien, absent ou illisible : lstat le dira
            else:
                links += 1
                if target.startswith("/"):
                    current = base
                pending += [p for p in target.split("/") if p][::-1]
                continue
        current = candidate
    return current


def locate(path: str) -> str:
    """Où lire `path`, sans suivre le lien s'il en est un."""
    base = root()
    return _resolve(path, base, follow_last=False) if base else path


def real(path: str) -> str:
    """Où lire ce que `path` désigne, tous liens suivis."""
    base = root()
    return _resolve(path, base, follow_last=True) if base else os.path.realpath(path)


def display(path: str) -> str:
    """Chemin sur la machine d'un chemin rendu par `locate` ou `real`."""
    base = root()
    return "/" + os.path.relpath(path, base) if base and path != base else "/" if base else path


def _mount_points() -> set[str]:
    with open(MOUNTINFO, encoding="utf-8", errors="surrogateescape") as lines:
        return {re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split(" ")[4]) for line in lines}


def check_visible(located: str) -> None:
    """Lève NotMounted si `located` n'est couvert par aucun montage de la machine.

    Sans ce contrôle, un montage oublié ferait passer tous les fichiers pour
    absents, et cette absence deviendrait la référence.
    """
    base = root()
    if not base:
        return
    mounts, current = _mount_points(), located
    while current not in mounts:
        if current == base or len(current) <= len(base):
            raise NotMounted(f"{display(located)} n'est pas monté dans le conteneur (voir docs/DOCKER.md)")
        current = os.path.dirname(current)
    if not os.path.isdir(current):
        # Le montage suit l'inode : un fichier remplacé (mv, vim, apt) resterait
        # figé dans son ancien état aux yeux du conteneur.
        raise NotMounted(f"{display(current)} est monté seul, son remplacement serait invisible : montez son dossier")


def check_ready() -> None:
    """Refuse de démarrer si la machine devait être montée et ne l'est pas."""
    base = root()
    if base and not any(m == base or m.startswith(base + "/") for m in _mount_points()):
        raise RuntimeError(
            f"Rien n'est monté sur {base} : le HIDS ne verrait pas votre machine. "
            f"Ajoutez -v /:{base}:ro,rslave (voir docs/DOCKER.md), "
            "ou HIDS_HOST_ROOT= (vide) pour ne surveiller que le conteneur."
        )


def hostname() -> str | None:
    """Nom de la machine : dans un conteneur, gethostname() rend un identifiant aléatoire."""
    if not root():
        return None
    try:
        return Path(real("/etc/hostname")).read_text().strip() or None
    except (OSError, UnicodeDecodeError):
        return None
