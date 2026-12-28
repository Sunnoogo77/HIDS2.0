import os

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Literal
from pathlib import Path
from pydantic import BaseModel

from app.core.config import settings
from app.core.security import require_admin
from app.integrity import hostfs
from app.integrity.fingerprint import is_inside


router = APIRouter(
    prefix="/api/fs",
    tags=["filesystem"],
    dependencies=[Depends(require_admin)],
)


class FsItem(BaseModel):
    name: str
    path: str
    type: Literal["file", "dir"]


class FsListResponse(BaseModel):
    cwd: str
    items: list[FsItem]


def _parse_allowlist(raw: str) -> list[Path]:
    if not raw:
        return []
    items = [p.strip() for p in raw.split(",") if p.strip()]
    return [Path(p).expanduser() for p in items]


# Limite la navigation a ces racines (configurable via FS_ALLOWLIST)
ALLOWED_ROOTS: list[Path] = _parse_allowlist(settings.FS_ALLOWLIST)


def _is_under_allowed_roots(path: str) -> bool:
    """`path` et les racines sont des chemins de la machine surveillée."""
    target = hostfs.real(path)
    return any(is_inside(target, hostfs.real(str(root))) for root in ALLOWED_ROOTS)


@router.get("/list", response_model=FsListResponse)
def list_entries(
    path: str = Query("/", description="Chemin absolu sur le serveur"),
    kind: Literal["any", "file", "dir"] = Query("any")
):
    if "\x00" in path:
        raise HTTPException(status_code=400, detail="Invalid path")
    p = Path(path)
    if not p.is_absolute():
        raise HTTPException(status_code=400, detail="Path must be absolute")

    if not _is_under_allowed_roots(path):
        raise HTTPException(status_code=403, detail="Path not allowed or FS allowlist not configured")

    p = Path(hostfs.real(path))
    # Si le chemin demande est un fichier, on liste son dossier parent
    if p.is_file():
        p = p.parent

    if not p.exists():
        raise HTTPException(status_code=404, detail="Path not found")

    try:
        items: list[FsItem] = []
        for entry in sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())):
            # Un lien qui sort des racines autorisées n'est pas révélé.
            if entry.is_symlink() and not _is_under_allowed_roots(hostfs.display(str(entry))):
                continue
            t = "dir" if os.path.isdir(hostfs.real(hostfs.display(str(entry)))) else "file"
            if kind != "any" and t != kind:
                continue
            items.append(FsItem(name=entry.name, path=hostfs.display(str(entry)), type=t))
        return FsListResponse(cwd=hostfs.display(str(p)), items=items)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")
