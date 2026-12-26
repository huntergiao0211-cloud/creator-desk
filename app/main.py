"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request

from app.auth.router import admin_router, router as auth_router
from app.config import get_settings
from app.tiktok.router import router as tiktok_router
from app.import_router import router as import_router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Validate required configuration and create the token table on startup."""

    # Settings intentionally has no defaults for required values.  Let its
    # validation error abort startup when the environment is incomplete.
    settings = get_settings()
    from app.auth.service import init_db
    from app.models.video import VideoStore
    from app.models.import_job import ImportJobStore
    from app.models.import_batch import BatchStore
    from app.models.user import UserStore

    init_db(settings.database_path)
    VideoStore(settings.database_path).initialize()
    ImportJobStore(settings.database_path)
    BatchStore(settings.database_path)
    UserStore(settings.database_path)
    yield


app = FastAPI(
    title="TikTok Video Dashboard API",
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(tiktok_router)
app.include_router(import_router)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name="index.html")


@app.get("/health", tags=["system"])
def health():
    from app.operations import health_payload
    import os
    path = os.getenv("TIKTOK_DB_PATH") or get_settings().database_path
    payload = health_payload(path)
    return JSONResponse(payload, status_code=200 if payload["status"] == "ok" else 503,
                        headers={"Cache-Control": "no-store"})


__all__ = ["app"]
