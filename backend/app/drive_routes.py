from collections.abc import Callable
from typing import Annotated

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from .contracts import GoogleDriveAuthorization, GoogleDriveConnect, GoogleDriveStatus
from .google_drive import GoogleDrive, GoogleDriveError
from .storage import Storage


def register_drive_routes(
    app: FastAPI, api: APIRouter, storage: Storage, drive: GoogleDrive, access: Callable[..., str],
) -> None:
    @api.get("/drive")
    def status(owner: str = Depends(access)) -> GoogleDriveStatus:
        return drive.status(owner)

    @api.post("/drive/connect")
    def connect(request: GoogleDriveConnect, owner: str = Depends(access)) -> GoogleDriveAuthorization:
        if not drive.enabled:
            raise HTTPException(503, "Google Drive is not configured for this workspace.")
        if not storage.has_project(request.project_id, owner=owner):
            raise HTTPException(404, "Project not found.")
        return GoogleDriveAuthorization.model_validate({"authorization_url": drive.authorize(request, owner)})

    @api.delete("/drive")
    def disconnect(owner: str = Depends(access)) -> GoogleDriveStatus:
        drive.store.disconnect(owner)
        return drive.status(owner)

    @app.get("/api/v1/drive/callback", response_class=HTMLResponse, include_in_schema=False)
    async def callback(
        state: Annotated[str, Query(min_length=32, max_length=128)] = "",
        code: Annotated[str | None, Query(max_length=2048)] = None,
    ) -> HTMLResponse:
        success = False
        if not state:
            description = "Open WattReady and choose Connect Google Drive to start. This address is only for Google's return step."
        elif not drive.enabled:
            description = "Google Drive authorization is not configured for this deployment."
        else:
            try:
                success = await run_in_threadpool(drive.complete, state, code)
                description = (
                    "Return to your WattReady tab to see the connection."
                    if success else
                    "The request expired or consent was cancelled. Start a new connection in WattReady."
                )
            except GoogleDriveError as error:
                description = (
                    "Choose the same Google account you used to sign in to WattReady and grant Drive access."
                    if error.reauthorize else
                    "Google could not complete authorization. Start a new connection in WattReady."
                )
            except httpx.HTTPStatusError:
                description = "Google could not open that folder. Check access with your signed-in Google account."
            except (InvalidToken, httpx.HTTPError, ValueError):
                description = "Authorization could not be completed. Start a new connection in WattReady."
        if success:
            drive.wake.set()
        title = "Google Drive connected" if success else "Google Drive connection incomplete"
        return HTMLResponse(
            f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f'</head><body><main><h1>{title}</h1><p>{description}</p>'
            '<p><a href="/">Open WattReady</a></p></main></body></html>' ,
            status_code=200 if success else 400,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"},
        )
