"""Boucle de l'agent : relever ce qui a bougé, l'envoyer, recevoir les consignes.

L'agent ne juge rien. Il ne connaît pas les références, qui restent sur le
serveur : prendre le contrôle de cette machine ne permet pas de les modifier.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
from datetime import datetime, timezone

from app.agent import identity
from app.agent.client import Unreachable
from app.agent.spool import BATCH_REPORTS, Spool
from app.agent.version import VERSION
from app.agent.watcher import Watcher
from app.core.config import settings
from app.integrity import fingerprint, hostfs

PROTOCOL = 1
STATE, STATUS = "state.json", "status.json"
DEBOUNCE = 1  # une copie de fichiers provoque une rafale d'événements
MAX_COOLDOWN = 300
MAX_BACKOFF = 60
REFUSED_BACKOFF = 300


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def log(message: str) -> None:
    # Les noms de fichiers sont choisis par d'autres : pas de saut de ligne ni de séquence de terminal.
    print(ascii(message)[1:-1] if not message.isprintable() else message, file=sys.stderr, flush=True)


class Item:
    def __init__(self, config: dict):
        self.key = (config["kind"], config["id"])
        self.due = 0.0  # analyser tout de suite
        self.checked = -float("inf")
        self.cooldown = float(DEBOUNCE)
        self.triggered = False
        self.error: str | None = None
        self.known: str | None = None
        self.handled = config["scan_request"]
        self.update(config)

    def update(self, config: dict) -> None:
        self.path, self.active, self.seconds = config["path"], config["active"], config["seconds"]
        self.requested = config["scan_request"]


def _watches(kind: str, path: str, manifest: dict) -> set:
    """Dossiers à suivre pour voir bouger cet élément."""
    located, real = hostfs.locate(path), hostfs.real(path)
    out = {(os.path.dirname(p), os.path.basename(p)) for p in (located, real)}
    if kind == "folder" and manifest.get(fingerprint.TARGET, manifest[fingerprint.ROOT])["t"] == "dir":
        out.add((real, None))
        out |= {(os.path.join(real, name), None) for name, entry in manifest.items()
                if entry["t"] == "dir" and name not in (fingerprint.ROOT, fingerprint.TARGET)}
    return out


class Runner:
    def __init__(self, client):
        self.client = client
        self.session = secrets.token_hex(8)
        self.spool = Spool(settings.DATA_DIR / "spool", settings.SPOOL_MAX_MB * 1024 * 1024)
        self.lock = threading.RLock()
        self.items: dict[tuple, Item] = {}
        self.checks: dict[tuple, dict] = {}
        self.config: str | None = None
        self.stopping = threading.Event()
        self.scan_wake = threading.Event()
        self.sync_wake = threading.Event()
        self.batch = BATCH_REPORTS
        self.hold = 0.0  # quota du serveur atteint : rester présent, sans envoyer de relevés
        self.failure: str | None = None
        self.watcher = Watcher(self.touched, settings.MAX_WATCHES)
        # Serveur injoignable au démarrage : surveiller quand même, d'après les dernières consignes.
        saved = identity.read(STATE)
        try:
            self._assign(saved["items"])
            self.config = saved["config"]
        except (TypeError, KeyError):
            pass

    # --- consignes ---

    def _assign(self, configs: list[dict]) -> None:
        with self.lock:
            wanted = {(c["kind"], c["id"]): c for c in configs if c["kind"] in fingerprint.OBSERVERS}
            for key in [k for k in self.items if k not in wanted]:
                del self.items[key]
                self.checks.pop(key, None)
                self.watcher.watch(key, None)
            for key, config in wanted.items():
                item = self.items.get(key)
                if item is None:
                    item = self.items[key] = Item(config)
                else:
                    if config["seconds"] != item.seconds:
                        item.due = min(item.due, time.monotonic() + config["seconds"])
                    item.update(config)
                if not item.active:
                    self.watcher.watch(key, None)
                waiting, state = self.spool.queued(key)
                # Sans relevé en route, c'est le serveur qui sait ce qu'il a reçu.
                item.known = state if waiting else config["state"]
        self.scan_wake.set()

    def touched(self, key: tuple | None) -> None:
        """Appelée par inotify."""
        with self.lock:
            moment = time.monotonic()
            for item in self.items.values() if key is None else filter(None, [self.items.get(key)]):
                if item.active and not item.triggered:
                    item.triggered = True
                    # Un journal qui s'écrit sans cesse est analysé de moins en moins souvent.
                    item.due = min(item.due, max(moment + DEBOUNCE, item.checked + item.cooldown))
        self.scan_wake.set()

    # --- analyses ---

    def _next(self) -> tuple[Item | None, float]:
        with self.lock:
            moment, soonest = time.monotonic(), 3600.0
            for item in self.items.values():
                if item.requested != item.handled:
                    return item, 0
                if item.active:
                    if item.due <= moment:
                        return item, 0
                    soonest = min(soonest, item.due - moment)
            return None, soonest

    def scan_loop(self) -> None:
        while not self.stopping.is_set():
            self.scan_wake.clear()
            item, delay = self._next()
            if item is None:
                self.scan_wake.wait(delay)
                continue
            try:
                self.scan(item)
            except Exception as exc:  # une analyse en échec ne doit pas arrêter les autres
                log(f"Analyse de {item.path} impossible : {type(exc).__name__} : {exc}")

    def scan(self, item: Item) -> None:
        kind, item_id = item.key
        with self.lock:
            forced = item.requested != item.handled
            item.handled = item.requested
            triggered, item.triggered = item.triggered, False
            began, idle = time.monotonic(), time.monotonic() - item.checked
            # Posé d'avance : si l'analyse lève, on ne recommence pas aussitôt.
            item.due = began + item.seconds
        path, moment, error, manifest = item.path, now_iso(), None, None
        try:
            if fingerprint.is_own(hostfs.real(path)):
                raise fingerprint.ScanError("ce dossier est celui de l'agent")
            manifest = fingerprint.OBSERVERS[kind](path)
        except fingerprint.ScanError as exc:
            error = str(exc)
        except Exception as exc:
            error = f"erreur interne ({type(exc).__name__})"
        fresh = manifest is not None and item.active and self.watcher.watch(item.key, _watches(kind, path, manifest))
        report = {"kind": kind, "id": item_id, "time": moment}
        with self.lock:
            if self.items.get(item.key) is not item:
                return  # retiré pendant l'analyse
            item.checked = time.monotonic()
            if triggered:
                quiet = idle > 4 * item.cooldown
                item.cooldown = DEBOUNCE if quiet else min(item.cooldown * 2, MAX_COOLDOWN)
                item.cooldown = max(item.cooldown, 2 * (item.checked - began))
            if fresh:
                # Quelque chose a pu bouger entre la lecture et la pose du guet.
                self.touched(item.key)
            if error is not None:
                if error == item.error and not forced:
                    return
                self.spool.add({**report, "error": error})
                item.error, item.known = error, None
            else:
                state = fingerprint.state(manifest)
                if state == item.known:
                    self.checks[item.key] = {**report, "state": state}
                    if not forced:
                        return
                else:
                    self.spool.add({**report, "state": state, "manifest": manifest})
                    self.checks.pop(item.key, None)
                    item.error, item.known = None, state
        self.sync_wake.set()

    # --- échanges ---

    def _body(self, reports: list, checks: list, stopping: bool) -> bytes:
        head = {
            "protocol": PROTOCOL, "version": VERSION, "os": self.os, "session": self.session, "clock": now_iso(),
            "realtime": self.watcher.enabled and not self.watcher.full, "config": self.config,
            "last_seq": self.spool.last, "pending": max(0, len(self.spool) - len(reports)),
            "checks": checks, "stopping": stopping,
        }
        return json.dumps(head).encode()[:-1] + b',"reports":[' + b",".join(body for _, body in reports) + b"]}"

    def sync(self, stopping: bool = False, timeout: float = 60) -> dict:
        held = time.monotonic() < self.hold
        reports = [] if held else self.spool.batch(self.batch)
        with self.lock:
            checks = dict(self.checks)
        try:
            reply = self.client.sync(self._body(reports, list(checks.values()), stopping), timeout)
        except Unreachable as exc:
            if exc.status == 413 and reports:
                self._too_large(reports)
            raise
        self.batch = BATCH_REPORTS
        if reply["retry_after"]:
            self.hold = time.monotonic() + reply["retry_after"]
        self.spool.acknowledge(reply["last_seq"] if not reply["conflict"] else 0)
        if reply["conflict"]:
            log("Le serveur a déjà reçu des relevés plus récents : renumérotation de la file")
            self.spool.renumber(reply["last_seq"])
        with self.lock:
            for key, check in checks.items():
                if self.checks.get(key) is check:
                    del self.checks[key]
        if reply["items"] is not None:
            self._assign(reply["items"])
            self.config = reply["config"]
            identity.write(STATE, {"items": reply["items"], "config": reply["config"]})
        return reply

    def _too_large(self, reports: list) -> None:
        if len(reports) > 1:
            self.batch = 1
            return
        seq, body = reports[0]
        report = json.loads(body)
        self.spool.replace(seq, {"kind": report["kind"], "id": report["id"], "time": report["time"],
                                 "error": "relevé trop volumineux : surveillez un sous-dossier"})

    def _status(self, error: str | None) -> None:
        status = identity.read(STATUS) or {}
        if error is None:
            status["last_success"] = time.time()
        with self.lock:
            status.update(error=error, pending=len(self.spool), items=len(self.items),
                          realtime=self.watcher.enabled and not self.watcher.full)
        identity.write(STATUS, status, durable=False)

    def sync_loop(self) -> None:
        backoff = 1
        while not self.stopping.is_set():
            self.sync_wake.clear()
            try:
                reply = self.sync()
                backoff, error = 1, None
                patient = time.monotonic() < self.hold
                delay = 0 if len(self.spool) and not patient else reply["interval"]
            except Exception as exc:
                error = str(exc) if isinstance(exc, Unreachable) else f"{type(exc).__name__} : {exc}"
                status = exc.status if isinstance(exc, Unreachable) else 0
                delay = getattr(exc, "retry_after", 0) or (REFUSED_BACKOFF if status == 401 else backoff)
                backoff, patient = min(backoff * 2, MAX_BACKOFF), True
            if error != self.failure:
                log(f"Serveur : {error}" if error else "Serveur : connecté")
                self.failure = error
            try:
                self._status(error)
            except OSError as exc:
                log(f"État non enregistré : {exc}")
            # Un nouveau relevé part tout de suite, sauf si le serveur est en difficulté.
            (self.stopping if patient else self.sync_wake).wait(delay)

    def stop(self) -> None:
        self.stopping.set()
        self.scan_wake.set()
        self.sync_wake.set()

    def run(self) -> None:
        self.os = identity.describe_os()
        if self.watcher.enabled:
            self.watcher.start()
        threading.Thread(target=self.scan_loop, name="scan", daemon=True).start()
        log(f"Agent {VERSION} démarré, {len(self.items)} élément(s) connus")
        self.sync_loop()
        try:
            self.sync(stopping=True, timeout=5)
        except Exception as exc:
            log(f"Arrêt non signalé au serveur : {exc}")
