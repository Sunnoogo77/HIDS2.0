from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app import engine
from app.core.clock import iso, utcnow

router = APIRouter(prefix="/api", tags=["status"])


@router.get("/status")
def status():
    """Sonde publique (Docker, supervision) : elle ne révèle rien de ce qui est surveillé."""
    ok = engine.health()["ok"]
    return JSONResponse({"status": "ok" if ok else "degraded", "timestamp": iso(utcnow())})
