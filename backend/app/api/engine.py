from typing import Literal

from fastapi import APIRouter, Depends, Request

from app import engine
from app.core.security import actor, get_current_user, require_admin
from app.db.models import StatusEnum, User
from app.services import monitoring_service as service

router = APIRouter(prefix="/api/engine", tags=["engine"], dependencies=[Depends(get_current_user)])

KINDS = ("file", "folder", "ip")
Kind = Literal["file", "folder", "ip"]


def _mode(counts: dict[str, int]) -> str:
    if counts["active"]:
        return "running"
    return "paused" if counts["paused"] else "stopped"


@router.get("/state")
def state():
    counts = {kind: service.counts(kind) for kind in KINDS}
    total = {key: sum(c[key] for c in counts.values()) for key in ("active", "paused", "stopped")}
    return {**{kind: {**c, "mode": _mode(c)} for kind, c in counts.items()}, "engine": _mode(total)}


@router.get("/health")
def health():
    return engine.health()


def _set(kinds, status: StatusEnum, request: Request, admin: User) -> dict:
    return {"ok": True, "changed": sum(service.set_all(k, status, actor(request, admin)) for k in kinds)}


@router.post("/all/start")
def start_all(request: Request, admin: User = Depends(require_admin)):
    return _set(KINDS, StatusEnum.active, request, admin)


@router.post("/all/pause")
def pause_all_kinds(request: Request, admin: User = Depends(require_admin)):
    return _set(KINDS, StatusEnum.paused, request, admin)


@router.post("/all/stop")
def stop_all_kinds(request: Request, admin: User = Depends(require_admin)):
    return _set(KINDS, StatusEnum.stopped, request, admin)


@router.post("/{kind}/resume-all")
def resume_all(kind: Kind, request: Request, admin: User = Depends(require_admin)):
    return _set((kind,), StatusEnum.active, request, admin)


@router.post("/{kind}/pause-all")
def pause_all(kind: Kind, request: Request, admin: User = Depends(require_admin)):
    return _set((kind,), StatusEnum.paused, request, admin)


@router.post("/{kind}/stop-all")
def stop_all(kind: Kind, request: Request, admin: User = Depends(require_admin)):
    return _set((kind,), StatusEnum.stopped, request, admin)
