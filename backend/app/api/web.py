"""Interface compilée, servie par l'API : une seule image, une seule origine."""
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.core.config import settings

router = APIRouter(include_in_schema=False)

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


@router.api_route("/{path:path}", methods=["GET", "HEAD"])
def web(path: str):
    if path.split("/")[0] in ("api", "ws"):
        raise HTTPException(404, "Not Found")
    root = Path(settings.WEB_DIR).resolve()
    try:
        asset = (root / path).resolve()
        found = asset.is_relative_to(root) and asset.is_file()
    except (OSError, ValueError):
        found = False
    # Toute autre adresse est une page de l'interface, que son routeur affichera.
    headers = {"Content-Security-Policy": CSP, "Cache-Control": "no-cache"}
    if found and path.startswith("assets/"):
        headers["Cache-Control"] = "public, max-age=31536000, immutable"  # nom = empreinte
    return FileResponse(asset if found else root / "index.html", headers=headers)
