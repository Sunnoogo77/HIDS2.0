import asyncio
import json
from urllib.parse import urlsplit

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.config import settings
from app.core.security import COOKIE, user_from_token
from app.services.network_streamer import ConnectionStreamer, clamp_interval_ms

router = APIRouter()
streamer = ConnectionStreamer()

AUTH_TIMEOUT = 5
RECHECK_SECONDS = 30


def _origin_allowed(websocket: WebSocket) -> bool:
    """Le navigateur n'applique pas CORS aux WebSockets : c'est au serveur de vérifier."""
    origin = websocket.headers.get("origin")
    if origin is None:
        return True  # client hors navigateur
    return origin in settings.origins or urlsplit(origin).netloc == websocket.headers.get("host")


@router.websocket("/ws/network")
async def ws_network(websocket: WebSocket, interval_ms: int = Query(500)):
    """Le jeton vient du cookie de session, sinon du premier message, `{"token": "…"}`.

    Dans l'URL, il finissait dans les journaux du serveur et des proxys.
    """
    if not _origin_allowed(websocket) or streamer.full:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    token = websocket.cookies.get(COOKIE)
    try:
        if token is None:
            first = json.loads(await asyncio.wait_for(websocket.receive_text(), AUTH_TIMEOUT))
            token = first.get("token") if isinstance(first, dict) else None
    except (asyncio.TimeoutError, ValueError, KeyError):
        token = None
    except WebSocketDisconnect:
        return
    if not isinstance(token, str) or not await asyncio.to_thread(user_from_token, token):
        await websocket.close(code=1008)
        return

    await streamer.register(websocket, clamp_interval_ms(interval_ms))
    receive = asyncio.ensure_future(websocket.receive_text())
    try:
        while True:
            done, _ = await asyncio.wait({receive}, timeout=RECHECK_SECONDS)
            if done:
                receive.result()  # lève WebSocketDisconnect à la fermeture
                receive = asyncio.ensure_future(websocket.receive_text())
            # Un compte désactivé ou un jeton expiré ne garde pas son flux ouvert.
            elif not await asyncio.to_thread(user_from_token, token):
                await websocket.close(code=1008)
                break
    except WebSocketDisconnect:
        pass
    finally:
        receive.cancel()
        await streamer.unregister(websocket)
