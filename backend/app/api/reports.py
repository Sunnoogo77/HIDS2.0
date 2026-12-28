from fastapi import APIRouter, Depends, Query

from app import engine
from app.api.metrics import monitored
from app.core.clock import iso, utcnow
from app.core.config import settings
from app.core.scheduler import count_jobs
from app.core.security import get_current_user
from app.events import store
from app.models.monitoring import IPItemRead, PathItemRead
from app.services import agent_service
from app.services import monitoring_service as service

router = APIRouter(prefix="/api", tags=["reports"], dependencies=[Depends(get_current_user)])


@router.get("/reports")
def report(limit_events: int = Query(50, ge=0, le=1000),
           host_id: str | None = Query(None, max_length=64, description="Inventaire et alertes d'une seule machine")):
    """Rapport JSON : couverture, état d'intégrité, dernières alertes."""
    events, _ = store.search(limit=max(1, limit_events), alerts=True, agent_id=agent_service.agent_id_of(host_id))
    counts = monitored()
    inventory = {
        plural: [model.model_validate(i).model_dump(mode="json") for i in service.list_items(kind, 0, 10_000, host_id)]
        for plural, kind, model in (("files", "file", PathItemRead), ("folders", "folder", PathItemRead),
                                    ("ips", "ip", IPItemRead))
    }
    return {
        "report": {"title": "HIDS-Web JSON Report", "version": settings.VERSION, "generatedAt": iso(utcnow()),
                   "host": store.HOST_NAME},
        "metrics": {
            "monitored": {k: v["total"] if isinstance(v, dict) else v for k, v in counts.items()},
            "scheduler": count_jobs(),
        },
        "health": engine.health(),
        "inventory": inventory,
        "events": events[:limit_events],
    }
