"""Cycle de vie du moteur : démarrage, signe de vie, arrêt."""
from datetime import timedelta

from sqlalchemy import select

from app.core import scheduler
from app.core.clock import iso, utcnow
from app.core.logging import logger
from app.db.migrations import migrate
from app.db.models import Agent, EngineState, MonitoredFile, MonitoredFolder, MonitoredIP
from app.db.session import read_tx, write_tx
from app.events import store
from app.export import config as export_config
from app.export import delivery
from app.integrity import audit, hostfs, scanner
from app.services import agent_service
from app.services.ip_monitor import scan_ip

HEARTBEAT_SECONDS = 60
# Au-delà, une interruption est signalée même si l'arrêt était propre.
BLIND_SECONDS = 300

MODELS = {**scanner.MODELS, "ip": MonitoredIP}


def run_scan(kind: str, item_id: int) -> None:
    if kind == "ip":
        scan_ip(item_id)
    else:
        scanner.scan(kind, item_id)


def schedule(kind: str, item, now: bool = False) -> None:
    """Aligne la planification sur l'état de l'élément. `now` : analyser sans attendre."""
    if getattr(item, "agent_id", ""):
        # L'agent planifie lui-même, d'après ce que lui répond `agent_service.sync`.
        if now:
            request_scan(kind, item.id)
        return
    if item.status == "active" and not getattr(item, "deleted_at", None):
        scheduler.schedule_item(kind, item.id, item.frequency.value, None if now else item.last_scan, run_scan)
    else:
        scheduler.unschedule_item(kind, item.id)


def request_scan(kind: str, item_id: int) -> None:
    """Demande une analyse à l'agent, qui la verra à son prochain échange."""
    with write_tx() as db:
        db.get(MODELS[kind], item_id).scan_request += 1


def _local(model):
    """Éléments actifs que ce serveur analyse lui-même."""
    query = select(model).where(model.status == "active")
    return query if model is MonitoredIP else query.where(model.agent_id == "", model.deleted_at.is_(None))


def heartbeat() -> None:
    with write_tx() as db:
        db.get(EngineState, 1).heartbeat = utcnow()


def _announce_start() -> bool:
    """Journalise le démarrage. Vrai si la surveillance avait été interrompue."""
    with write_tx() as db:
        state = db.get(EngineState, 1)
        now = utcnow()
        blind = int((now - state.heartbeat).total_seconds()) if state.heartbeat else 0
        details = {"last_heartbeat": iso(state.heartbeat), "blind_seconds": max(0, blind)} if state.heartbeat else {}
        crashed = state.heartbeat is not None and not state.clean_stop
        interrupted = crashed or blind > BLIND_SECONDS
        if interrupted:
            why = "sans arrêt propre " if crashed else ""
            store.append(db, category="engine", action="started_after_gap", severity="medium",
                         message=f"Surveillance reprise après {max(0, blind)} s d'interruption {why}".rstrip(),
                         details=details)
        else:
            store.append(db, category="engine", action="started", severity="info",
                         message="Surveillance démarrée", details=details)
        state.heartbeat, state.clean_stop = now, False
        return interrupted


def start() -> None:
    hostfs.check_ready()
    # Lu en premier : mieux vaut ne pas démarrer que croire à tort que le journal est copié.
    exports = export_config.load()
    migrate()
    interrupted = _announce_start()
    sch = scheduler.get_scheduler()
    with read_tx() as db:
        for kind, model in MODELS.items():
            for item in db.scalars(_local(model)):
                schedule(kind, item, now=interrupted)
    scheduler.schedule_system("heartbeat", HEARTBEAT_SECONDS, heartbeat)
    scheduler.schedule_system("retention", 3600, store.prune)
    scheduler.schedule_system("audit", 86400, audit.daily_check, now=True)
    agent_service.start()
    delivery.start(exports, health)
    sch.start()
    logger.info("Moteur démarré, %d élément(s) planifié(s)", scheduler.count_jobs()["total"])


def stop() -> None:
    scheduler.shutdown_scheduler()
    with write_tx() as db:
        state = db.get(EngineState, 1)
        state.heartbeat, state.clean_stop = utcnow(), True
        store.append(db, category="engine", action="stopped", severity="low", message="Surveillance arrêtée")
    delivery.stop()


def health() -> dict:
    """Le moteur surveille-t-il vraiment ? Un voyant vert ne doit pas mentir."""
    now = utcnow()
    overdue, failing = [], []
    with read_tx() as db:
        state = db.get(EngineState, 1)
        for kind, model in MODELS.items():
            for item in db.scalars(_local(model)):
                period = timedelta(seconds=scheduler.FREQ_SECONDS[item.frequency.value])
                name = {"kind": kind, "id": item.id, "target": getattr(item, "path", None) or item.ip}
                if now - (item.last_scan or item.created_at) > 2 * period:
                    overdue.append(name)
                if getattr(item, "integrity", None) == "error":
                    failing.append({**name, "error": item.last_error})
        alive = state.heartbeat is not None and (now - state.heartbeat).total_seconds() < 3 * HEARTBEAT_SECONDS
        return {
            "ok": bool(scheduler.get_scheduler().running and alive and not overdue and not failing),
            "scheduler_running": bool(scheduler.get_scheduler().running),
            "heartbeat": iso(state.heartbeat), "host_id": state.host_id, "host_name": store.HOST_NAME,
            "overdue": overdue, "failing": failing,
            # À part : un SIEM en panne n'empêche pas de surveiller.
            "export_failing": [d["name"] for d in delivery.status() if not d["ok"]],
            # À part aussi : la panne est sur l'autre machine.
            "agents_offline": list(db.scalars(select(Agent.name).where(Agent.offline, Agent.revoked_at.is_(None)))),
        }
