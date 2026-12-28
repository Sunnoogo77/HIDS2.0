"""File des relevés à envoyer, gardée sur le disque.

Le serveur ou le réseau peuvent tomber, la machine redémarrer : ce qui a été vu
partira plus tard, dans l'ordre. Chaque relevé porte un numéro, son nom de
fichier. Un numéro qui manque à l'arrivée signale une perte ou un effacement.
"""
from __future__ import annotations

import gzip
import json
import os
import threading
from pathlib import Path

BATCH_REPORTS = 100
BATCH_BYTES = 32 * 1024 * 1024
LAST = "last_seq"


class Spool:
    def __init__(self, folder: Path, max_bytes: int):
        self.folder, self.max_bytes = folder, max_bytes
        self.lock = threading.RLock()
        folder.mkdir(parents=True, exist_ok=True)
        for leftover in folder.glob("*.tmp"):
            leftover.unlink()
        self.sizes: dict[int, int] = {}
        # Dernier état mis en file, par élément.
        self.items: dict[int, tuple[str, int]] = {}
        self.states: dict[int, str | None] = {}
        for path in sorted(folder.glob("*.json.gz")):
            seq = int(path.name.split(".")[0])
            try:
                self._index(seq, self._load(seq), path.stat().st_size)
            except (OSError, EOFError, ValueError, KeyError):
                path.unlink()  # abîmé par une coupure : le trou sera signalé
        try:
            self.last = int((folder / LAST).read_text())
        except (OSError, ValueError):
            self.last = 0
        self.last = max([self.last, *self.sizes])

    def _path(self, seq: int) -> Path:
        return self.folder / f"{seq:015d}.json.gz"

    def _load(self, seq: int) -> dict:
        with gzip.open(self._path(seq), "rt", encoding="ascii") as source:
            return json.load(source)

    def _index(self, seq: int, report: dict, size: int) -> None:
        self.sizes[seq] = size
        self.items[seq] = (report["kind"], report["id"])
        self.states[seq] = report.get("state")

    def _write(self, path: Path, data: bytes) -> None:
        temporary = path.with_name(path.name + ".tmp")
        with open(temporary, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)

    def _store(self, seq: int, report: dict) -> None:
        data = gzip.compress(json.dumps(report, separators=(",", ":")).encode("ascii"), 5)
        self._write(self._path(seq), data)
        self._index(seq, report, len(data))

    def add(self, report: dict) -> int:
        with self.lock:
            seq = self.last + 1
            self._store(seq, report)
            self._remember(seq)
            while sum(self.sizes.values()) > self.max_bytes and len(self.sizes) > 1:
                self._drop(min(self.sizes))
            return seq

    def _remember(self, seq: int) -> None:
        self.last = seq
        self._write(self.folder / LAST, str(seq).encode())

    def _drop(self, seq: int) -> None:
        self._path(seq).unlink()
        for index in (self.sizes, self.items, self.states):
            del index[seq]

    def __len__(self) -> int:
        return len(self.sizes)

    def queued(self, key: tuple[str, int]) -> tuple[bool, str | None]:
        """Cet élément attend-il d'être envoyé, et quel est son dernier état en file ?"""
        with self.lock:
            found = [seq for seq, item in self.items.items() if item == key]
            return bool(found), self.states[max(found)] if found else None

    def batch(self, reports: int = BATCH_REPORTS) -> list[tuple[int, bytes]]:
        """Plus anciens relevés, chacun en JSON avec son numéro."""
        out, size = [], 0
        with self.lock:
            for seq in sorted(self.sizes)[:reports]:
                with gzip.open(self._path(seq), "rb") as source:
                    body = b'{"seq":%d,' % seq + source.read()[1:]
                size += len(body)
                if out and size > BATCH_BYTES:
                    break
                out.append((seq, body))
        return out

    def acknowledge(self, seq: int) -> None:
        with self.lock:
            for done in [s for s in self.sizes if s <= seq]:
                self._drop(done)

    def replace(self, seq: int, report: dict) -> None:
        with self.lock:
            if seq in self.sizes:
                self._store(seq, report)

    def renumber(self, after: int) -> None:
        """Le serveur a déjà reçu ces numéros-là : repartir plus loin sans rien perdre."""
        with self.lock:
            waiting = sorted(self.sizes)
            start = max(after, self.last) + 1
            for offset, seq in enumerate(waiting):
                target = start + offset
                os.replace(self._path(seq), self._path(target))
                for index in (self.sizes, self.items, self.states):
                    index[target] = index.pop(seq)
            self._remember(start + len(waiting) - 1)
