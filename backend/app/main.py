from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import engine
from app.api import (
    agent, auth, cli, engine as engine_api, events, export, fs, hosts, metrics, monitoring, network, network_ws, reports, status, users,
)
from app.core.config import settings


@asynccontextmanager
async def lifespan(_app: FastAPI):
    engine.start()
    yield
    engine.stop()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.VERSION,
    lifespan=lifespan,
    docs_url="/docs" if settings.ENABLE_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.ENABLE_DOCS else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=False,  # le jeton passe par l'en-tête Authorization
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, exc: RequestValidationError):
    # La réponse par défaut renvoie la valeur reçue, mot de passe compris.
    return JSONResponse(
        {"detail": [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]}, status_code=422)


for module in (status, auth, users, monitoring, events, metrics, reports, engine_api, export, fs, network, network_ws,
               hosts, agent, cli):
    app.include_router(module.router)

if settings.WEB_DIR:
    from app.api import web

    app.include_router(web.router)  # en dernier : il répond à tout le reste
