"""Lecture du journal. Il n'existe volontairement aucune route pour l'effacer."""
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query

from app.core.clock import utcnow
from app.core.security import get_current_user, require_admin
from app.events import store
from app.events.schema import Category, Severity
from app.integrity import audit
from app.services import agent_service

router = APIRouter(prefix="/api", tags=["events"], dependencies=[Depends(get_current_user)])


@router.get("/events")
def list_events(
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=1000),
    after: int | None = Query(None, ge=0, description="Lit dans l'ordre à partir de ce numéro (export, agents)"),
    alerts: bool | None = Query(None, description="true : gravité medium et plus"),
    severity: Severity | None = None,
    category: Category | None = None,
    kind: Literal["file", "folder", "ip"] | None = None,
    item_id: int | None = None,
    contains: str | None = Query(None, max_length=200),
    host_id: str | None = Query(None, description="Une seule machine (voir GET /api/hosts)"),
):
    items, total = store.search(page=page, limit=limit, after=after, alerts=alerts, severity=severity,
                                category=category, kind=kind, item_id=item_id, contains=contains,
                                agent_id=agent_service.agent_id_of(host_id))
    return {"items": items, "total": total, "page": page, "page_count": max(1, -(-total // limit))}


@router.get("/events/activity")
def activity(days: int = Query(14, ge=1, le=90), host_id: str | None = Query(None, max_length=64)):
    """Par heure, en UTC : le client regroupe selon son fuseau."""
    return {"days": days, "items": store.activity(utcnow() - timedelta(days=days), agent_service.agent_id_of(host_id))}


@router.get("/integrity/verify", dependencies=[Depends(require_admin)])
def verify():
    """Contrôle les sceaux du journal et de toutes les références."""
    return audit.verify_all()
