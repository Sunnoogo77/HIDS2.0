"""Planification des analyses.

Les jobs vivent en mémoire et sont reconstruits depuis la base au démarrage.
L'ancien `jobs.db` contenait des objets pickle : qui pouvait écrire ce fichier
faisait exécuter du code par le HIDS.
"""
from datetime import datetime, timedelta, timezone

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.jobstores.base import JobLookupError
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.core.clock import utcnow
from app.core.config import settings

FREQ_SECONDS = {"minutely": 60, "hourly": 3600, "daily": 86400, "weekly": 604800}

_scheduler: BackgroundScheduler | None = None


def get_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler(
            timezone=timezone.utc,
            executors={
                "default": ThreadPoolExecutor(settings.SCAN_WORKERS),
                # Le battement de cœur ne doit pas attendre qu'une analyse finisse.
                "system": ThreadPoolExecutor(1),
            },
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": None},
        )
    return _scheduler


def next_run(last_scan: datetime | None, seconds: int, now: datetime | None = None) -> datetime:
    """Une analyse en retard part tout de suite ; un redémarrage ne remet pas le délai à zéro."""
    now = now or utcnow()
    if last_scan is None:
        return now
    # Une date dans le futur (horloge reculée) ne doit pas suspendre la surveillance.
    return min(max(now, last_scan + timedelta(seconds=seconds)), now + timedelta(seconds=seconds))


def schedule_item(kind: str, item_id: int, frequency: str, last_scan: datetime | None, func) -> None:
    seconds = FREQ_SECONDS[frequency]
    get_scheduler().add_job(
        func,
        IntervalTrigger(seconds=seconds, timezone=timezone.utc),
        id=f"{kind}:{item_id}",
        replace_existing=True,
        args=[kind, item_id],
        next_run_time=next_run(last_scan, seconds),
    )


def schedule_system(name: str, seconds: int, func, now: bool = False) -> None:
    get_scheduler().add_job(
        func,
        IntervalTrigger(seconds=seconds, timezone=timezone.utc),
        id=f"system:{name}",
        replace_existing=True,
        executor="system",
        next_run_time=utcnow() + timedelta(seconds=0 if now else seconds),
    )


def unschedule_item(kind: str, item_id: int) -> None:
    try:
        get_scheduler().remove_job(f"{kind}:{item_id}")
    except JobLookupError:
        pass


def count_jobs() -> dict[str, int]:
    counts = {"file": 0, "folder": 0, "ip": 0}
    for job in get_scheduler().get_jobs():
        kind = job.id.split(":", 1)[0]
        if kind in counts:
            counts[kind] += 1
    return {**counts, "total": sum(counts.values())}


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None
