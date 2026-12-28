"""Routes appelées par les agents. Ils n'ont ni compte ni accès au reste de l'API."""
import json
import threading
import zlib

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.core.security import client_ip
from app.models.host import AgentEnroll
from app.services import agent_bundle, agent_service as service

router = APIRouter(prefix="/api/agent", tags=["agent"])

# Un relevé de 200 000 fichiers pèse environ 15 Mo compressé, 50 Mo une fois ouvert.
MAX_BODY = 32 * 1024 * 1024
MAX_OPENED = 96 * 1024 * 1024
# Les gros messages passent un par un, pour borner la mémoire.
LARGE = 256 * 1024
_large = threading.Lock()


def _refused(ip: str | None, exc: Exception) -> HTTPException:
    service.report_refusal(ip, str(exc))
    return HTTPException(401, str(exc))


@router.get(f"/{agent_bundle.FILE_NAME}", include_in_schema=False)
def download():
    """L'agent lui-même. Il ne contient aucun secret."""
    return Response(agent_bundle.content(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{agent_bundle.FILE_NAME}"'})


@router.post("/enroll", status_code=201)
def enroll(data: AgentEnroll, request: Request):
    ip = client_ip(request)
    try:
        agent_id, name, key = service.enroll(data.token, data.model_dump(exclude={"token"}), ip)
    except service.Refused as exc:
        raise _refused(ip, exc) from None
    return {"id": agent_id, "name": name, "key": key}


def _authenticate(request: Request) -> str:
    scheme, _, key = request.headers.get("Authorization", "").partition(" ")
    try:
        if scheme.lower() != "bearer":
            raise service.Refused("clé absente")
        return service.authenticate(key.strip())
    except service.Refused as exc:
        raise _refused(client_ip(request), exc) from None


def _open(body: bytes) -> dict:
    try:
        stream = zlib.decompressobj(wbits=31)
        data = stream.decompress(body, MAX_OPENED)
        if stream.unconsumed_tail:
            raise HTTPException(413, "Message trop volumineux")
        payload = json.loads(data) if stream.eof else None
    except (zlib.error, ValueError, RecursionError):
        payload = None
    if not isinstance(payload, dict):
        raise HTTPException(400, "Message illisible")
    return payload


def _sync(agent_id: str, body: bytes, ip: str | None) -> dict:
    try:
        if len(body) < LARGE:
            return service.sync(agent_id, _open(body), ip)
        with _large:
            return service.sync(agent_id, _open(body), ip)
    except service.BadRequest as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/sync")
async def sync(request: Request):
    # L'identité d'abord : un inconnu ne fait pas lire 32 Mo au serveur.
    agent_id = await run_in_threadpool(_authenticate, request)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise HTTPException(413, "Message trop volumineux")
    return await run_in_threadpool(_sync, agent_id, bytes(body), client_ip(request))
