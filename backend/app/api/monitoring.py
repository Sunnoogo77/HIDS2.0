"""Éléments surveillés. Tout compte peut lire ; seul un administrateur agit."""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request

from app import engine
from app.core.security import actor, get_current_user, require_admin
from app.db.models import User
from app.db.session import read_tx
from app.events import store
from app.events.schema import printable
from app.integrity import baselines, diff, fingerprint, hostfs, scanner, sensitive
from app.models.monitoring import (
    AcceptRequest, FrequencyUpdate, IPItemCreate, IPItemRead, PathItemCreate, PathItemRead, StatusUpdate,
)
from app.services import agent_service, monitoring_service as service
from app.services.ip_monitor import scan_ip

router = APIRouter(prefix="/api/monitoring", tags=["monitoring"], dependencies=[Depends(get_current_user)])


def _found(call, *args):
    try:
        return call(*args)
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/catalog")
def catalog():
    """Chemins sensibles connus, avec la raison de les surveiller."""
    return [{"pattern": s.pattern, "title": s.title, "why": s.why,
             "techniques": sensitive.technique_list(s.techniques)} for s in sensitive.CATALOG]


def _add_common_routes(plural: str, kind: str, create_model, read_model) -> None:
    @router.get(f"/{plural}", response_model=list[read_model], name=f"list_{plural}")
    def list_items(skip: int = Query(0, ge=0), limit: int = Query(1000, ge=1, le=10_000),
                   host_id: str | None = Query(None, description="Une seule machine")):
        return service.list_items(kind, skip, limit, host_id)

    @router.post(f"/{plural}", response_model=read_model, status_code=201, name=f"add_{kind}")
    def add_item(data: create_model, request: Request, admin: User = Depends(require_admin)):
        try:
            return service.add_item(kind, data, actor(request, admin))
        except service.AlreadyMonitored as exc:
            raise HTTPException(409, str(exc)) from None
        except (ValueError, hostfs.NotMounted) as exc:
            raise HTTPException(400, str(exc)) from None
        except agent_service.NotFound as exc:
            raise HTTPException(404, str(exc)) from None

    @router.get(f"/{plural}/{{item_id}}", response_model=read_model, name=f"read_{kind}")
    def read_item(item_id: int):
        return _found(service.get_item, kind, item_id)

    @router.patch(f"/{plural}/{{item_id}}/frequency", response_model=read_model, name=f"set_{kind}_frequency")
    def set_frequency(item_id: int, data: FrequencyUpdate, request: Request, admin: User = Depends(require_admin)):
        return _found(service.set_frequency, kind, item_id, data.frequency, actor(request, admin))

    @router.patch(f"/{plural}/{{item_id}}/status", response_model=read_model, name=f"set_{kind}_status")
    def set_status(item_id: int, data: StatusUpdate, request: Request, admin: User = Depends(require_admin)):
        return _found(service.set_status, kind, item_id, data.status, actor(request, admin))

    @router.delete(f"/{plural}/{{item_id}}", status_code=204, name=f"remove_{kind}")
    def remove_item(item_id: int, request: Request, admin: User = Depends(require_admin)):
        _found(service.remove_item, kind, item_id, actor(request, admin))

    @router.post(f"/{plural}/{{item_id}}/scan-now", status_code=202, name=f"scan_{kind}_now",
                 dependencies=[Depends(require_admin)])
    def scan_now(item_id: int, tasks: BackgroundTasks):
        item = _found(service.get_item, kind, item_id)
        if kind != "ip" and item.agent_id:
            engine.request_scan(kind, item_id)
        elif kind == "ip":
            tasks.add_task(scan_ip, item_id, force=True)
        else:
            tasks.add_task(scanner.scan, kind, item_id, force=True)
        return {"queued": True, "type": f"{kind}_scan", "id": item_id}


def _add_integrity_routes(plural: str, kind: str) -> None:
    @router.get(f"/{plural}/{{item_id}}/changes", name=f"{kind}_changes")
    def changes(item_id: int, limit: int = Query(500, ge=1, le=5000)):
        """Écart entre la référence et le dernier état observé, à examiner avant de le valider."""
        with read_tx() as db:
            item = db.get(scanner.MODELS[kind], item_id)
            if item is None or item.deleted_at:
                raise HTTPException(404, "Élément introuvable")
            result = {"integrity": item.integrity, "signature": item.observed_signature,
                      "sensitive": sensitive.explain(item.path) or sensitive.explain(f"{item.path}/"), "changes": [], "changes_total": 0}
            if not item.observed_manifest or not item.reference_version:
                return result
            try:
                rows, reference = baselines.load(db, item, kind)
            except baselines.BaselineTampered as exc:
                raise HTTPException(409, f"Référence falsifiée : {exc}") from None
            found = diff.compare(reference, fingerprint.unpack(item.observed_manifest),
                                 partial=rows[-1].origin == baselines.PARTIAL)
        return {**result, "changes": printable([diff.describe(c) for c in found[:limit]]),
                "changes_total": len(found)}

    @router.get(f"/{plural}/{{item_id}}/history", name=f"{kind}_history")
    def history(item_id: int, page: int = Query(1, ge=1), limit: int = Query(50, ge=1, le=500)):
        """Toutes les références depuis la première, et ce qui s'est passé entre elles.

        Reste lisible après le retrait de l'élément.
        """
        with read_tx() as db:
            item = db.get(scanner.MODELS[kind], item_id)
            if item is None:
                raise HTTPException(404, "Élément introuvable")
            path, references = item.path, [baselines.summary(r) for r in baselines.versions(db, kind, item_id)]
        events, total = store.search(page=page, limit=limit, kind=kind, item_id=item_id)
        return {"path": path, "references": references, "events": events, "events_total": total}

    @router.post(f"/{plural}/{{item_id}}/accept", name=f"accept_{kind}")
    def accept(item_id: int, data: AcceptRequest, request: Request, admin: User = Depends(require_admin)):
        """Déclare le changement légitime. Les références précédentes sont conservées."""
        _found(service.get_item, kind, item_id)
        try:
            return scanner.accept(kind, item_id, signature=data.signature, reason=data.reason,
                                  actor=actor(request, admin))
        except scanner.StaleReview:
            raise HTTPException(409, "L'état a changé depuis votre examen : relancez une analyse") from None
        except scanner.Busy:
            raise HTTPException(409, "Une analyse est en cours, réessayez dans un instant") from None
        except (baselines.BaselineTampered, fingerprint.ScanError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from None


for _plural, _kind in (("files", "file"), ("folders", "folder")):
    _add_common_routes(_plural, _kind, PathItemCreate, PathItemRead)
    _add_integrity_routes(_plural, _kind)
_add_common_routes("ips", "ip", IPItemCreate, IPItemRead)
