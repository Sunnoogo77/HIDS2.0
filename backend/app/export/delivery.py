"""File d'attente et envoi vers les SIEM.

La file est le journal lui-même : chaque destination retient en base le numéro
du dernier événement livré. Une coupure du réseau ou un redémarrage ne perdent
donc rien, et rien n'est stocké en double. Chaque destination a son fil
d'exécution : un SIEM en panne ne retarde ni les autres, ni les analyses.
"""
import threading
import time
from datetime import datetime

from sqlalchemy import select

from app.core import scheduler
from app.core.clock import iso, utcnow
from app.core.logging import logger
from app.db.models import EngineState, ExportState
from app.db.session import read_tx, write_tx
from app.events import store
from app.events.schema import SEVERITIES
from app.export import config as export_config
from app.export import transports
from app.export.transports import DeliveryError

POLL_SECONDS = 30  # pour les événements écrits par un autre processus (scripts)
MAX_BACKOFF = 300
ALERT_AFTER = 300  # une coupure plus courte n'est pas une alerte
FLUSH_SECONDS = 5

ACTIVE = "active"
REMOVED = "removed"


class Worker(threading.Thread):
    def __init__(self, config):
        super().__init__(name=f"export-{config.name}", daemon=True)
        self.config = config
        self.transport = transports.build(config)
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.deadline: float | None = None

    # --- boucle ---

    def run(self) -> None:
        delay = 1
        while not self._expired():
            self.wake.clear()
            try:
                more = self.step()
                delay = 1
            except Exception as exc:
                if not isinstance(exc, DeliveryError):
                    logger.exception("Export %s : erreur interne", self.config.name)
                self._failed(str(exc) if isinstance(exc, DeliveryError) else f"erreur interne ({type(exc).__name__})")
                if self.stopping.wait(delay):
                    return  # la suite partira au prochain démarrage
                delay = min(delay * 2, MAX_BACKOFF)
                continue
            if more:
                continue
            if self.stopping.is_set():
                return
            self.wake.wait(POLL_SECONDS)

    def _expired(self) -> bool:
        return self.deadline is not None and time.monotonic() > self.deadline

    def stop(self) -> None:
        self.deadline = time.monotonic() + FLUSH_SECONDS
        self.stopping.set()
        self.wake.set()

    # --- un lot ---

    def step(self) -> bool:
        """Envoie le lot suivant. Vrai s'il en reste peut-être d'autres."""
        with read_tx() as db:
            cursor = db.get(ExportState, self.config.name).cursor
        events, lost = store.read_after(cursor, self.config.batch)
        if not events and not lost:
            return False
        last = events[-1]["seq"] if events else cursor + lost
        wanted = [e for e in events if self._wanted(e)]
        refused = self.transport.send(wanted) if wanted else []
        if wanted and len(refused) == len(wanted):
            # Tout refuser ressemble plus à un mauvais réglage qu'à de mauvais événements.
            raise DeliveryError(f"les {len(wanted)} événement(s) présentés sont refusés : {self.transport.refusal}")
        self._delivered(cursor, last, len(wanted) - len(refused), [wanted[i] for i in refused], lost)
        return True

    def _wanted(self, event: dict) -> bool:
        return (event["action"] == "heartbeat"
                or SEVERITIES.index(event["severity"]) >= SEVERITIES.index(self.config.min_severity))

    def _delivered(self, cursor: int, last: int, sent: int, refused: list[dict], lost: int) -> None:
        name = self.config.name
        with write_tx() as db:
            state = db.get(ExportState, name)
            if state.cursor == cursor:  # sinon une reprise a été demandée entre-temps
                state.cursor = last
            state.sent += sent
            state.refused += len(refused)
            state.lost += lost
            now = utcnow()
            if sent:
                state.last_success = now
                if state.alerted:
                    _journal(db, "export_restored", "low", f"L'export vers {name} fonctionne de nouveau",
                             destination=name, failing_since=iso(state.failing_since))
                state.failing_since, state.alerted, state.last_error = None, False, None
            if lost:
                _journal(db, "export_lost", "high",
                         f"{lost} événement(s) effacé(s) par la rétention avant leur envoi à {name}",
                         destination=name, after=cursor, count=lost)
            # Le refus d'un compte rendu de refus n'en produit pas un autre.
            reported = [e for e in refused if e["action"] != "export_refused"]
            if reported:
                _journal(db, "export_refused", "medium",
                         f"{name} a refusé {len(reported)} événement(s), conservé(s) dans le journal local",
                         destination=name, error=self.transport.refusal, sequences=[e["seq"] for e in reported][:50], count=len(reported))

    def _failed(self, error: str) -> None:
        name = self.config.name
        logger.warning("Export %s : %s", name, error)
        try:
            with write_tx() as db:
                state = db.get(ExportState, name)
                now = utcnow()
                state.last_error = error
                state.failing_since = state.failing_since or now
                if not state.alerted and (now - state.failing_since).total_seconds() >= ALERT_AFTER:
                    state.alerted = True
                    _journal(db, "export_failed", "medium", f"Le journal n'est plus copié vers {name} : {error}",
                             destination=name, error=error, failing_since=iso(state.failing_since))
        except Exception:
            logger.exception("Export %s : état non enregistré", name)


def _journal(db, action: str, severity: str, message: str, **details) -> None:
    store.append(db, category="engine", action=action, severity=severity, message=message, details=details)


# --- cycle de vie ---

_workers: list[Worker] = []


def _notify(_event: dict) -> None:
    for worker in _workers:
        worker.wake.set()


store.add_sink(_notify)


def _register(config: export_config.ExportConfig) -> None:
    """Aligne la base sur la configuration et inscrit au journal ce qui a changé.

    Retirer une destination est un bon moyen d'agir sans témoin : cela se voit.
    """
    with write_tx() as db:
        head = db.get(EngineState, 1).head_seq
        known = {row.name: row for row in db.scalars(select(ExportState))}
        added, changed, removed = [], [], []
        for destination in config.destinations:
            row = known.pop(destination.name, None)
            if row is None:
                db.add(ExportState(name=destination.name, target=destination.target, status=ACTIVE,
                                   cursor=head if destination.start == "now" else 0,
                                   sent=0, refused=0, lost=0, alerted=False))
                added.append(destination.target)
            elif row.status == REMOVED or row.target != destination.target:
                (added if row.status == REMOVED else changed).append(destination.target)
                row.target, row.status = destination.target, ACTIVE
        for row in known.values():
            if row.status != REMOVED:
                row.status = REMOVED
                removed.append(row.target)
        if added or changed or removed:
            _journal(db, "export_changed", "medium" if changed or removed else "info",
                     f"Destinations de l'export : {len(added)} ajoutée(s), {len(changed)} modifiée(s), "
                     f"{len(removed)} retirée(s)", added=added, changed=changed, removed=removed)


def start(config: export_config.ExportConfig, health) -> None:
    """`health` : fonction qui rend l'état du moteur, joint au signe de vie."""
    _register(config)
    _workers[:] = [Worker(d) for d in config.destinations]
    for worker in _workers:
        worker.start()
        logger.info("Export vers %s", worker.config.target)
    if _workers and config.heartbeat_minutes:
        scheduler.schedule_system("export_heartbeat", config.heartbeat_minutes * 60,
                                  lambda: heartbeat(health(), config.heartbeat_minutes))


def heartbeat(health: dict, minutes: int) -> None:
    store.emit(category="engine", action="heartbeat", severity="info", message="Surveillance en cours",
               details={"ok": health["ok"], "overdue": len(health["overdue"]), "failing": len(health["failing"]),
                        "interval_minutes": minutes})


def stop() -> None:
    """Laisse quelques secondes aux derniers événements, dont l'arrêt lui-même."""
    for worker in _workers:
        worker.stop()
    for worker in _workers:
        worker.join(FLUSH_SECONDS + 1)
    _workers.clear()


def resend(name: str, after: int) -> int:
    """Reprend l'envoi après le numéro donné. Rend l'ancienne position."""
    with write_tx() as db:
        state = db.get(ExportState, name)
        if state is None or state.status == REMOVED:
            raise ValueError(f"destination inconnue : {name}")
        old, state.cursor = state.cursor, max(0, min(after, db.get(EngineState, 1).head_seq))
    return old


def _age(value: datetime | None) -> int | None:
    return int((utcnow() - value).total_seconds()) if value else None


def status() -> list[dict]:
    with read_tx() as db:
        head = db.get(EngineState, 1).head_seq
        rows = db.scalars(select(ExportState).where(ExportState.status == ACTIVE).order_by(ExportState.name)).all()
        return [{
            "name": r.name, "target": r.target, "ok": r.failing_since is None,
            "last_seq": r.cursor, "pending": max(0, head - r.cursor),
            "sent": r.sent, "refused": r.refused, "lost": r.lost,
            "last_success": iso(r.last_success), "failing_since": iso(r.failing_since),
            "failing_seconds": _age(r.failing_since), "last_error": r.last_error,
        } for r in rows]
