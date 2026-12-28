"""La version terminal, proposée au téléchargement comme l'agent. Elle ne contient aucun secret."""
from functools import lru_cache

from fastapi import APIRouter, Response

from app.cli import bundle

router = APIRouter(prefix="/api/cli", tags=["cli"])


@lru_cache(maxsize=1)
def content() -> bytes:
    return bundle.build()


@router.get("/hids.pyz", include_in_schema=False)
def download():
    return Response(content(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="hids.pyz"'})
