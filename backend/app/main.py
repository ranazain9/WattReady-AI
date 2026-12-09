import json
import logging
import sqlite3
from asyncio import Event, Semaphore, create_task, gather
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic.json_schema import models_json_schema

from .authorization import WorkspaceSessions, operator_access
from .config import Settings
from .contracts import (
    FUTURE_CONTRACTS,
    ApiProblem,
    Health,
    ProjectCreate,
    ProjectPage,
    SolarProject,
    UploadedDocument,
)
from .drive_routes import register_drive_routes
from .drive_storage import DriveStore
from .google_drive import GoogleDrive, run_drive_import
from .google_login import GoogleLogin, register_login_routes
from .preflight_worker import run_preflight_worker
from .review_routes import register_review_routes
from .storage import Storage
from .uploads import receive_pdf

logger = logging.getLogger("wattready.http")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
            "method": record.method,
            "route": record.route,
            "status": record.status,
            "duration_ms": record.duration_ms,
        })


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger.handlers[:] = [handler]
    logger.setLevel(level)
    logger.propagate = False


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    storage = Storage(settings.database_path)
    drive = GoogleDrive(DriveStore(storage), settings)
    sessions = WorkspaceSessions(storage)
    login = GoogleLogin(settings, sessions)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        storage.initialize()
        drive.store.initialize()
        sessions.initialize()
        stop = Event()
        workers = []
        if settings.automatic_preflight:
            workers.append(create_task(run_preflight_worker(storage, stop)))
        if drive.enabled:
            workers.append(create_task(run_drive_import(drive, stop)))
        try:
            yield
        finally:
            stop.set()
            drive.wake.set()
            await gather(*workers)

    app = FastAPI(
        title="WattReady AI",
        version="0.1.0",
        summary="Solar interconnection project and document intake",
        lifespan=lifespan,
    )
    access = operator_access(settings, storage, sessions, login.origin)
    api = APIRouter(prefix="/api/v1", dependencies=[Depends(access)])
    upload_slots = Semaphore(3)

    @app.middleware("http")
    async def log_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            logger.info("request_completed", extra={
                "method": request.method,
                "route": getattr(route, "path", None),
                "status": status,
                "duration_ms": round((perf_counter() - started) * 1000, 2),
            })

    @app.exception_handler(sqlite3.Error)
    async def storage_error(_: Request, __: sqlite3.Error) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Storage unavailable."})

    @app.get("/api/v1/health", responses={503: {"model": Health}})
    def health(response: Response) -> Health:
        try:
            storage.ping()
        except sqlite3.Error:
            response.status_code = 503
            return Health(status="unavailable")
        return Health(status="ok")

    @api.post("/projects", status_code=201, responses={503: {"model": ApiProblem}})
    def create_project(data: ProjectCreate, owner: str = Depends(access)) -> SolarProject:
        return storage.create_project(data, owner=owner)

    @api.get("/projects", responses={503: {"model": ApiProblem}})
    def list_projects(
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0, le=2**63 - 101)] = 0,
        owner: str = Depends(access),
    ) -> ProjectPage:
        return storage.list_projects(limit, offset, owner=owner)

    @api.post(
        "/projects/{project_id}/documents",
        status_code=201,
        responses={code: {"model": ApiProblem} for code in (400, 404, 408, 413, 415, 429, 503, 507)},
        openapi_extra={"requestBody": {
            "required": True,
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
        }},
    )
    async def upload_document(project_id: UUID, request: Request) -> UploadedDocument:
        if upload_slots.locked():
            raise HTTPException(429, "Document intake is busy. Try again shortly.")
        async with upload_slots:
            return await receive_pdf(request, project_id, storage, settings)

    register_review_routes(api, storage)
    register_drive_routes(app, api, storage, drive, access)
    register_login_routes(app, login)
    app.include_router(api)

    default_openapi = app.openapi

    def openapi() -> dict:
        schema = default_openapi()
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        if "ApplicationReadinessReport" not in components:
            _, definitions = models_json_schema(
                [(model, "serialization") for model in FUTURE_CONTRACTS],
                ref_template="#/components/schemas/{model}",
            )
            components.update(definitions["$defs"])
        return schema

    app.openapi = openapi
    return app


app = create_app()
