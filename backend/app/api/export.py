"""État de l'export vers les SIEM. Lecture seule : il se règle dans `export.json`."""
from fastapi import APIRouter, Depends

from app.core.security import require_admin
from app.export import delivery

router = APIRouter(prefix="/api/export", tags=["export"], dependencies=[Depends(require_admin)])


@router.get("")
def status():
    return {"destinations": delivery.status()}
