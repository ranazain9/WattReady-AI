from typing import Annotated

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from .contracts import GoogleDriveAuthorization, GoogleDriveConnect, GoogleDriveStatus
from .google_drive import GoogleDrive, GoogleDriveError
from .storage import Storage


def register_drive_routes(app: FastAPI, api: APIRouter, storage: Storage, drive: GoogleDrive) -> None:
    @api.get("/drive")
    def status() -> GoogleDriveStatus:
        return drive.status()

    @api.post("/drive/connect")
    def connect(request: GoogleDriveConnect) -> GoogleDriveAuthorization:
        if not drive.enabled:
            raise HTTPException(503, "Google Drive is not configured for this workspace.")
        if not storage.has_project(request.project_id):
            raise HTTPException(404, "Project not found.")
        return GoogleDriveAuthorization.model_validate({"authorization_url": drive.authorize(request)})

    @api.delete("/drive")
    def disconnect() -> GoogleDriveStatus:
        drive.store.disconnect()
        return drive.status()

    @app.get("/api/v1/drive/callback", response_class=HTMLResponse, include_in_schema=False)
    async def callback(
        state: Annotated[str, Query(min_length=32, max_length=128)] = "",
        code: Annotated[str | None, Query(max_length=2048)] = None,
    ) -> HTMLResponse:
        try:
            success = drive.enabled and await run_in_threadpool(drive.complete, state, code)
        except (GoogleDriveError, InvalidToken, httpx.HTTPError, ValueError):
            success = False
        if success:
            drive.wake.set()
        title = "Google Drive connected" if success else "Google Drive connection incomplete"
        description = (
            "Return to WattReady to check the connection."
            if success else "Return to WattReady, check your folder access, and start a new connection."
        )
        return HTMLResponse(
            f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f'</head><body><main><h1>{title}</h1><p>{description}</p></main></body></html>',
            status_code=200 if success else 400,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"},
        )
