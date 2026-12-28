from fastapi import APIRouter, Depends, Query

from app.core.scheduler import count_jobs
from app.core.security import get_current_user
from app.events import store
from app.services import monitoring_service as service

router = APIRouter(prefix="/api", tags=["metrics"], dependencies=[Depends(get_current_user)])


def monitored() -> dict:
    counts = {plural: service.counts(kind) for plural, kind in
              (("files", "file"), ("folders", "folder"), ("ips", "ip"))}
    return {**counts, "total": sum(c["total"] for c in counts.values())}


@router.get("/metrics")
def metrics(limit_events: int = Query(10, ge=0, le=1000)):
    last, total = store.search(limit=max(1, limit_events))
    _, alerts = store.search(limit=1, alerts=True)
    return {"monitored": monitored(), "scheduler": count_jobs(),
            "events": {"count": total, "alerts": alerts, "last": last[:limit_events]}}
