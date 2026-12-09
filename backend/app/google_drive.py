import logging
from asyncio import Event, wait_for
from base64 import urlsafe_b64encode
from hashlib import sha256
from secrets import token_urlsafe
from sqlite3 import Error as StorageError
from time import monotonic
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .config import Settings
from .contracts import GoogleDriveConnect, GoogleDriveStatus
from .drive_storage import Connection, DriveStore
from .storage import LEGACY_OWNER, PreflightQueueFull, QuotaExceeded
from .uploads import PDF_HEADER

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
FILES_URL = "https://www.googleapis.com/drive/v3/files"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
FOLDER_MIME = "application/vnd.google-apps.folder"
PDF_MIME = "application/pdf"
logger = logging.getLogger("wattready.drive")


class GoogleDriveError(Exception):
    def __init__(self, *, reauthorize: bool = False, reset_cursor: bool = False) -> None:
        self.reauthorize = reauthorize
        self.reset_cursor = reset_cursor


class GoogleToken(BaseModel):
    access_token: str
    refresh_token: str | None = None
    scope: str | None = None


class DriveFile(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(pattern=r"^[A-Za-z0-9_-]{5,128}$")
    name: str = ""
    mime_type: str = Field(alias="mimeType")
    version: str = ""
    size: int = Field(default=0, ge=0)
    parents: list[str] = Field(default_factory=list)
    trashed: bool = False


class DrivePage(BaseModel):
    files: list[DriveFile] = Field(default_factory=list)
    next_page_token: str | None = Field(default=None, alias="nextPageToken")


class GoogleDrive:
    def __init__(self, store: DriveStore, settings: Settings) -> None:
        self.store = store
        self.settings = settings
        self.wake = Event()
        self.cipher: Fernet | None = None
        redirect = settings.google_redirect_uri
        if (
            settings.automatic_preflight
            and settings.google_client_id
            and settings.google_client_secret
            and redirect
            and (redirect.scheme == "https" or redirect.host in {"localhost", "127.0.0.1"})
            and redirect.path == "/api/v1/drive/callback"
            and redirect.query is None
            and redirect.fragment is None
            and redirect.username is None
            and redirect.password is None
            and settings.google_token_encryption_key
        ):
            try:
                self.cipher = Fernet(settings.google_token_encryption_key.get_secret_value())
            except ValueError:
                logger.warning("google_drive_invalid_encryption_key")

    @property
    def enabled(self) -> bool:
        return self.cipher is not None

    def status(self, owner: str = LEGACY_OWNER) -> GoogleDriveStatus:
        if not self.enabled:
            return GoogleDriveStatus(status="unconfigured")
        connection = self.store.current(owner)
        if connection is None:
            return GoogleDriveStatus(status="disconnected")
        return GoogleDriveStatus.model_validate({
            "status": connection.status, "project_id": connection.project_id,
            "folder_name": connection.folder_name, "last_scan_at": connection.last_scan_at,
        })

    def authorize(self, request: GoogleDriveConnect, owner: str = LEGACY_OWNER) -> str:
        cipher = self._cipher()
        state = token_urlsafe(32)
        verifier = token_urlsafe(64)
        challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        self.store.begin(state, request, cipher.encrypt(verifier.encode()), owner)
        return f"{AUTH_URL}?{urlencode({
            'client_id': self.settings.google_client_id,
            'redirect_uri': str(self.settings.google_redirect_uri),
            'response_type': 'code',
            'scope': f'openid {SCOPE}' if owner != LEGACY_OWNER else SCOPE,
            'access_type': 'offline',
            'prompt': 'select_account consent',
            'state': state,
            'code_challenge': challenge,
            'code_challenge_method': 'S256',
        })}"

    def _cipher(self) -> Fernet:
        if self.cipher is None:
            raise GoogleDriveError()
        return self.cipher

    def _token(self, client: httpx.Client, form: dict[str, str]) -> GoogleToken:
        assert self.settings.google_client_secret is not None
        response = client.post(TOKEN_URL, data={
            **form,
            "client_id": self.settings.google_client_id,
            "client_secret": self.settings.google_client_secret.get_secret_value(),
        })
        if response.status_code >= 400:
            details = response.json() if response.status_code == 400 else None
            raise GoogleDriveError(
                reauthorize=isinstance(details, dict) and details.get("error") == "invalid_grant"
            )
        token = GoogleToken.model_validate(response.json())
        if token.scope is not None and SCOPE not in token.scope.split():
            raise GoogleDriveError(reauthorize=True)
        return token

    def complete(self, state: str, code: str | None) -> bool:
        cipher = self._cipher()
        pending = self.store.claim(state)
        if pending is None or code is None:
            return False
        _, folder_id, encrypted_verifier, owner = pending
        with httpx.Client(timeout=8) as client:
            token = self._token(client, {
                "code": code, "grant_type": "authorization_code",
                "code_verifier": cipher.decrypt(encrypted_verifier).decode(),
                "redirect_uri": str(self.settings.google_redirect_uri),
            })
            if not token.refresh_token:
                return False
            if owner != LEGACY_OWNER:
                profile = client.get(USERINFO, headers=self._headers(token.access_token))
                profile.raise_for_status()
                if f"google:{profile.json().get('sub')}" != owner:
                    raise GoogleDriveError(reauthorize=True)
            folder = self._metadata(client, token.access_token, folder_id)
        if folder.mime_type != FOLDER_MIME or folder.trashed:
            return False
        return self.store.finish(state, folder.name or "Google Drive folder",
                                 cipher.encrypt(token.refresh_token.encode()))

    @staticmethod
    def _headers(access_token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {access_token}"}

    def _metadata(self, client: httpx.Client, access_token: str, file_id: str) -> DriveFile:
        response = client.get(f"{FILES_URL}/{file_id}", headers=self._headers(access_token), params={
            "fields": "id,name,mimeType,version,size,parents,trashed",
            "supportsAllDrives": "true",
        })
        response.raise_for_status()
        return DriveFile.model_validate(response.json())

    def _page(self, client: httpx.Client, access_token: str, source: Connection) -> DrivePage:
        params = {
            "q": f"'{source.folder_id}' in parents and mimeType = '{PDF_MIME}' and trashed = false",
            "fields": "nextPageToken,files(id,mimeType,version,size)",
            "pageSize": "5",
            "orderBy": "createdTime",
            "includeItemsFromAllDrives": "true",
            "supportsAllDrives": "true",
        }
        if source.page_token:
            params["pageToken"] = source.page_token
        response = client.get(FILES_URL, params=params, headers=self._headers(access_token))
        if response.status_code == 400 and source.page_token:
            raise GoogleDriveError(reset_cursor=True)
        response.raise_for_status()
        return DrivePage.model_validate(response.json())

    def _download(self, client: httpx.Client, access_token: str, file_id: str) -> bytearray:
        body = bytearray()
        deadline = monotonic() + self.settings.upload_timeout_seconds
        with client.stream("GET", f"{FILES_URL}/{file_id}", headers=self._headers(access_token),
                           params={"alt": "media", "supportsAllDrives": "true"}) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes(chunk_size=64 * 1024):
                if monotonic() >= deadline or len(body) + len(chunk) > self.settings.max_upload_bytes:
                    return bytearray()
                body.extend(chunk)
        return body

    def scan(self, source: Connection, stop: Event) -> None:
        cipher = self._cipher()
        with httpx.Client(timeout=8) as client:
            token = self._token(client, {
                "grant_type": "refresh_token",
                "refresh_token": cipher.decrypt(source.encrypted_refresh_token).decode(),
            })
            page = self._page(client, token.access_token, source)
            for item in page.files:
                if stop.is_set():
                    return
                if (
                    item.mime_type != PDF_MIME or not item.version
                    or item.size > self.settings.max_upload_bytes
                    or self.store.imported(source, item.id, item.version)
                ):
                    continue
                try:
                    current = self._metadata(client, token.access_token, item.id)
                    if current.trashed or source.folder_id not in current.parents or current.version != item.version:
                        continue
                    body = self._download(client, token.access_token, item.id)
                    if not PDF_HEADER.match(body):
                        continue
                    current = self._metadata(client, token.access_token, item.id)
                except httpx.HTTPStatusError as error:
                    if error.response.status_code in {403, 404, 410}:
                        continue
                    raise
                if current.trashed or source.folder_id not in current.parents or current.version != item.version:
                    continue
                if not self.store.save_pdf(source, item.id, item.version, body, self.settings.storage_quota_bytes):
                    return
        self.store.record_scan(source.id, "connected", page.next_page_token)


async def run_drive_import(drive: GoogleDrive, stop: Event) -> None:
    while not stop.is_set():
        try:
            sources = await run_in_threadpool(drive.store.due_connections)
            for source in sources:
                if stop.is_set():
                    return
                try:
                    await run_in_threadpool(drive.scan, source, stop)
                except GoogleDriveError as error:
                    phase = "reauthorize" if error.reauthorize else "sync_error"
                    await run_in_threadpool(drive.store.record_scan, source.id, phase,
                                            None if error.reset_cursor else source.page_token)
                except (InvalidToken, httpx.HTTPError, ValueError, QuotaExceeded, PreflightQueueFull) as error:
                    logger.warning("google_drive_scan_failed (%s)", type(error).__name__)
                    phase = "reauthorize" if isinstance(error, InvalidToken) else "sync_error"
                    await run_in_threadpool(drive.store.record_scan, source.id, phase, source.page_token)
        except StorageError as error:
            logger.warning("google_drive_storage_unavailable (%s)", type(error).__name__)
        try:
            await wait_for(drive.wake.wait(), timeout=drive.settings.google_drive_poll_seconds)
            drive.wake.clear()
        except TimeoutError:
            continue
