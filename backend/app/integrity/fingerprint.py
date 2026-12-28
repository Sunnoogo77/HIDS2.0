"""Relevé d'un chemin : contenu, type, droits, propriétaire.

Un manifeste associe à chaque chemin relatif ("." pour la racine) une entrée :

    t type · h SHA-256 · s taille · m droits · u/g propriétaire · l cible du lien
    x attributs étendus sensibles · d périphérique · e erreur de lecture

`ct`, `mt` et `i` (dates et inode) sont relevés mais n'entrent pas dans la
signature : ils servent à repérer une écriture qui a remis le contenu d'origine.
"""
from __future__ import annotations  # l'agent tourne aussi avec Python 3.9

import errno
import hashlib
import json
import os
import stat
import zlib
from pathlib import Path

from app.core.audit_key import canonical
from app.core.config import settings
from app.integrity import hostfs

Manifest = dict[str, dict]
ROOT = "."
TARGET = "->"  # contenu du fichier désigné quand la racine est un lien
OBSERVED_ONLY = {"ct", "mt", "i"}
CHUNK = 1024 * 1024
# Capacités et ACL donnent des droits sans que les bits de mode changent.
XATTRS = ("security.capability", "system.posix_acl_access")
VIRTUAL_ROOTS = ("/proc", "/sys", "/dev")


class ScanError(Exception):
    """Le relevé est impossible ou serait incomplet : ne rien en conclure."""


def own_ids() -> set[tuple[int, int]]:
    """Dossiers où le HIDS écrit : les surveiller déclencherait des alertes sans fin.

    Identifiés par inode : dans un conteneur, le volume de données apparaît aussi
    sous un autre chemin, celui de la machine.
    """
    found = set()
    for path in (settings.DATA_DIR, settings.LOG_DIR):
        try:
            info = os.stat(path)
            found.add((info.st_dev, info.st_ino))
        except OSError:
            pass  # pas encore créé
    return found


def is_own(path: str) -> bool:
    """`path` est-il un dossier du HIDS, ou dans l'un d'eux ?"""
    own = own_ids()
    while True:
        try:
            info = os.stat(path)
            if (info.st_dev, info.st_ino) in own:
                return True
        except OSError:
            pass
        parent = os.path.dirname(path)
        if parent == path:
            return False
        path = parent


def is_inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _type(mode: int) -> str:
    for test, name in ((stat.S_ISREG, "file"), (stat.S_ISDIR, "dir"), (stat.S_ISLNK, "link"),
                       (stat.S_ISFIFO, "fifo"), (stat.S_ISSOCK, "socket"),
                       (stat.S_ISCHR, "char"), (stat.S_ISBLK, "block")):
        if test(mode):
            return name
    return "other"


def _hash_file(path: str, expected: os.stat_result) -> str:
    # O_NONBLOCK : si le fichier vient d'être remplacé par un tube, open() ne
    # bloque pas. O_NOFOLLOW : ni par un lien.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb", buffering=0) as handle:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (expected.st_dev, expected.st_ino):
            raise InterruptedError("fichier remplacé pendant l'analyse")
        digest = hashlib.sha256()
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
        return digest.hexdigest()


def _error(exc: OSError) -> str:
    return errno.errorcode.get(exc.errno, "EIO") if exc.errno else "EIO"


def _entry(path: str) -> dict:
    """Entrée d'un chemin, sans suivre les liens. Lève OSError si lstat échoue."""
    for _ in range(3):
        info = os.lstat(path)
        kind = _type(info.st_mode)
        entry = {
            "t": kind, "m": stat.S_IMODE(info.st_mode), "u": info.st_uid, "g": info.st_gid,
            "ct": info.st_ctime_ns, "mt": info.st_mtime_ns, "i": info.st_ino,
        }
        if kind in ("char", "block"):
            entry["d"] = info.st_rdev
        if kind == "link":
            try:
                entry["l"] = os.readlink(path)
            except OSError as exc:
                entry["e"] = _error(exc)
            return entry
        if hasattr(os, "getxattr") and kind in ("file", "dir"):
            for name in XATTRS:
                try:
                    entry.setdefault("x", {})[name] = os.getxattr(path, name, follow_symlinks=False).hex()
                except OSError:
                    pass
            if not entry.get("x"):
                entry.pop("x", None)
        if kind != "file":
            return entry
        entry["s"] = info.st_size
        if settings.MAX_FILE_MB and info.st_size > settings.MAX_FILE_MB * 1024 * 1024:
            entry["e"] = "TOO_LARGE"
            entry["sm"] = info.st_mtime_ns
            return entry
        try:
            entry["h"] = _hash_file(path, info)
            after = os.lstat(path)
        except InterruptedError:
            continue
        except OSError as exc:
            entry["e"] = _error(exc)
            return entry
        if (after.st_ino, after.st_size, after.st_mtime_ns) == (info.st_ino, info.st_size, info.st_mtime_ns):
            return entry
        # Écrit pendant la lecture : on recommence pour relever un état cohérent.
    if "h" not in entry:
        entry["e"] = "UNSTABLE"
    return entry


def _root_entry(path: str) -> dict:
    """Entrée d'un chemin déjà traduit par `hostfs`."""
    try:
        hostfs.check_visible(path)
        return _entry(path)
    except (FileNotFoundError, NotADirectoryError):
        # Un fichier absent est un état à part entière : /etc/ld.so.preload
        # n'existe normalement pas, et son apparition est un signal fort.
        return {"t": "absent"}
    except hostfs.NotMounted as exc:
        raise ScanError(str(exc)) from exc
    except OSError as exc:
        raise ScanError(f"accès impossible ({_error(exc)})") from exc


def observe_file(path: str) -> Manifest:
    manifest = {ROOT: _root_entry(hostfs.locate(path))}
    if manifest[ROOT]["t"] == "link":
        manifest[TARGET] = _root_entry(hostfs.real(path))
    return manifest


def observe_folder(path: str) -> Manifest:
    base = hostfs.locate(path)
    root = _root_entry(base)
    manifest: Manifest = {ROOT: root}
    if root["t"] == "link":
        base = hostfs.real(path)
        manifest[TARGET] = _root_entry(base)
    if manifest.get(TARGET, root)["t"] != "dir":
        return manifest

    own = own_ids()
    virtual = tuple(hostfs.root() + v for v in VIRTUAL_ROOTS)
    skipped = () if any(is_inside(base, v) for v in virtual) else virtual
    pending = [(base, "")]
    while pending:
        directory, prefix = pending.pop()
        try:
            with os.scandir(directory) as entries:
                names = [entry.name for entry in entries]
        except FileNotFoundError:
            continue  # supprimé pendant l'analyse
        except OSError as exc:
            manifest[prefix.rstrip("/") or ROOT]["e"] = _error(exc)
            continue
        real_directory = os.path.realpath(directory)
        for name in names:
            full = os.path.join(directory, name)
            if os.path.join(real_directory, name) in skipped:
                continue
            try:
                entry = _entry(full)
            except FileNotFoundError:
                continue
            except OSError as exc:
                entry = {"t": "unknown", "e": _error(exc)}
            if entry["t"] == "dir" and any(entry["i"] == inode for _, inode in own) and is_own(full):
                continue
            manifest[prefix + name] = entry
            if len(manifest) > settings.MAX_FOLDER_ENTRIES:
                raise ScanError(f"plus de {settings.MAX_FOLDER_ENTRIES} éléments : surveillez un sous-dossier")
            if entry["t"] == "dir":
                pending.append((full, prefix + name + "/"))
    return manifest


OBSERVERS = {"file": observe_file, "folder": observe_folder}


def signed(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if k not in OBSERVED_ONLY}


def state(manifest: Manifest) -> str:
    """Empreinte du relevé entier, dates et inodes compris : l'agent n'envoie que ce qui a bougé."""
    digest = hashlib.sha256()
    for path in sorted(manifest):
        line = canonical([path, manifest[path]])
        digest.update(len(line).to_bytes(8, "big") + line)
    return digest.hexdigest()


def signature(manifest: Manifest) -> str:
    return state({path: signed(entry) for path, entry in manifest.items()})


def content_hash(manifest: Manifest) -> str | None:
    """SHA-256 du contenu, comparable à `sha256sum`. N'a de sens que pour un fichier."""
    return manifest.get(TARGET, manifest.get(ROOT, {})).get("h")


def unreadable(manifest: Manifest) -> list[str]:
    return sorted(p for p, e in manifest.items() if "e" in e)


def pack(value) -> bytes:
    return zlib.compress(json.dumps(value, separators=(",", ":")).encode(), 6)


def unpack(blob: bytes):
    return json.loads(zlib.decompress(blob))


def legacy_folder_hash(path: str | Path) -> str | None:
    """Algorithme de la version 2.0 : contenus seuls, triés, sans les noms.

    Conservé pour une seule chose : vérifier, à la migration, qu'un dossier n'a
    pas bougé depuis sa dernière empreinte 2.0.
    """
    digests = []
    for root, _dirs, files in os.walk(path):
        for name in files:
            full = os.path.realpath(os.path.join(root, name))
            try:
                info = os.lstat(full)
                if stat.S_ISREG(info.st_mode):
                    digests.append(_hash_file(full, info))
            except OSError:
                continue
    if not digests:
        return "empty_folder" if os.path.isdir(path) else None
    return hashlib.sha256("".join(sorted(digests)).encode()).hexdigest()
