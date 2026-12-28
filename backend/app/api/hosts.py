"""Machines surveillées. Tout compte peut lire ; seul un administrateur agit."""
import shlex

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.clock import iso
from app.core.security import actor, get_current_user, require_admin
from app.db.models import User
from app.models.host import EnrollRequest, HostRename
from app.services import agent_bundle, agent_service as service

router = APIRouter(prefix="/api/hosts", tags=["hosts"], dependencies=[Depends(get_current_user)])


def _found(call, *args):
    try:
        return call(*args)
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from None


def _host(host_id: str) -> dict:
    found = next((h for h in service.hosts() if h["id"] == host_id), None)
    if found is None:
        raise HTTPException(404, "Machine introuvable")
    return found


@router.get("")
def list_hosts():
    return service.hosts()


@router.post("/enroll", status_code=201)
def create_enrollment(data: EnrollRequest, request: Request, admin: User = Depends(require_admin)):
    """Crée une invitation à usage unique. Le jeton n'est montré qu'ici."""
    row, token = _found(service.create_enrollment, data.name, data.host_id, data.expires_minutes,
                        actor(request, admin))
    server = str(request.base_url).rstrip("/")
    digest = agent_bundle.sha256()
    name = agent_bundle.FILE_NAME
    # L'empreinte vient de l'interface : un fichier altéré en route serait refusé.
    command = (f"curl -fsSO {shlex.quote(f'{server}/api/agent/{name}')} && "
               f"echo '{digest}  {name}' | sha256sum -c && "
               f"sudo python3 {name} install --server {shlex.quote(server)} --token {token}")
    return {"id": row.id, "token": token, "expires_at": iso(row.expires_at), "command": command, "sha256": digest}


@router.get("/enrollments", dependencies=[Depends(require_admin)])
def list_enrollments():
    return [{"id": e.id, "name": e.name, "host_id": e.agent_id, "created_by": e.created_by,
             "created_at": iso(e.created_at), "expires_at": iso(e.expires_at)} for e in service.enrollments()]


@router.delete("/enrollments/{enrollment_id}", status_code=204)
def cancel_enrollment(enrollment_id: int, request: Request, admin: User = Depends(require_admin)):
    _found(service.cancel_enrollment, enrollment_id, actor(request, admin))


@router.get("/{host_id}")
def read_host(host_id: str):
    return _host(host_id)


@router.patch("/{host_id}")
def rename_host(host_id: str, data: HostRename, request: Request, admin: User = Depends(require_admin)):
    if _host(host_id)["local"]:
        raise HTTPException(400, "Le nom du serveur se règle avec HIDS_HOST_NAME")
    _found(service.rename, host_id, data.name, actor(request, admin))
    return _host(host_id)


@router.delete("/{host_id}", status_code=204)
def revoke_host(host_id: str, request: Request, admin: User = Depends(require_admin)):
    if _host(host_id)["local"]:
        raise HTTPException(400, "La machine du serveur n'a pas d'agent à révoquer")
    _found(service.revoke, host_id, actor(request, admin))
