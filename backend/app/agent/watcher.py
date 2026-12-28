"""Alerte immédiate sous Linux : inotify dit quel élément vient de bouger.

Ce n'est qu'un déclencheur. L'analyse périodique continue, car inotify ne voit ni
ce qui se passe avant la pose d'un guet, ni les écritures par projection mémoire,
ni celles faites depuis une autre machine sur un disque partagé.
"""
from __future__ import annotations

import ctypes
import errno
import os
import struct
import sys
import threading

ATTRIB, CLOSE_WRITE, MOVED_FROM, MOVED_TO, CREATE, DELETE = 0x4, 0x8, 0x40, 0x80, 0x100, 0x200
DELETE_SELF, MOVE_SELF = 0x400, 0x800
UNMOUNT, OVERFLOW, IGNORED = 0x2000, 0x4000, 0x8000
ONLYDIR, DONT_FOLLOW = 0x1000000, 0x2000000
MASK = (ATTRIB | CLOSE_WRITE | MOVED_FROM | MOVED_TO | CREATE | DELETE | DELETE_SELF | MOVE_SELF
        | ONLYDIR | DONT_FOLLOW)
HEADER = struct.Struct("iIII")



class Watcher(threading.Thread):
    """`notify(key)` est appelée quand un élément est à revoir, `notify(None)` pour tous."""

    def __init__(self, notify, limit: int):
        super().__init__(name="watcher", daemon=True)
        self.notify, self.limit = notify, limit
        self.lock = threading.Lock()
        self.wanted: dict[tuple, set] = {}
        self.by_path: dict[str, int] = {}
        self.by_wd: dict[int, str] = {}
        self.full = False
        self.fd = -1
        if limit and sys.platform == "linux":
            self.libc = ctypes.CDLL(None, use_errno=True)
            self.fd = self.libc.inotify_init1(os.O_CLOEXEC)

    @property
    def enabled(self) -> bool:
        return self.fd >= 0

    def _add(self, path: str) -> bool:
        if path in self.by_path:
            return False
        if len(self.by_path) >= self.limit:
            self.full = True
            return False
        wd = self.libc.inotify_add_watch(self.fd, os.fsencode(path), MASK)
        if wd < 0:
            # Limite du système atteinte : le reste garde l'analyse périodique.
            self.full = self.full or ctypes.get_errno() == errno.ENOSPC
            return False
        previous = self.by_wd.get(wd)
        if previous is not None:
            self.by_path.pop(previous, None)  # même dossier sous un autre nom, ou renommé
        self.by_wd[wd], self.by_path[path] = path, wd
        return previous is None

    def watch(self, key: tuple, watches) -> bool:
        """Remplace les guets d'un élément. Vrai si un nouveau guet a été posé."""
        if not self.enabled:
            return False
        with self.lock:
            before = self.wanted.pop(key, set())
            if watches:
                self.wanted[key] = set(watches)
            used = {path for wanted in self.wanted.values() for path, _ in wanted}
            for path in {p for p, _ in before} - used:
                wd = self.by_path.pop(path, None)
                if wd is not None:
                    del self.by_wd[wd]
                    self.libc.inotify_rm_watch(self.fd, wd)
            if not watches:
                return False
            return any([self._add(path) for path in sorted({p for p, _ in watches})])

    def run(self) -> None:
        while self.enabled:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                return
            for key in self._changed(data):
                self.notify(key)

    def _changed(self, data: bytes) -> set:
        keys, offset = set(), 0
        with self.lock:
            while offset < len(data):
                wd, mask, _, length = HEADER.unpack_from(data, offset)
                offset += HEADER.size
                name = os.fsdecode(data[offset:offset + length].rstrip(b"\0"))
                offset += length
                if mask & OVERFLOW:
                    return {None}
                path = self.by_wd.get(wd)
                if path is None:
                    continue
                if mask & IGNORED:
                    del self.by_wd[wd]
                    self.by_path.pop(path, None)
                own = mask & (DELETE_SELF | MOVE_SELF | UNMOUNT | IGNORED) or not name
                for key, wanted in self.wanted.items():
                    if (path, None) in wanted or (path, name) in wanted or (
                            own and any(p == path for p, _ in wanted)):
                        keys.add(key)
        return keys
