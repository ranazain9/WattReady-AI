from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from time import time
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings
from .storage import LEGACY_OWNER, Storage

bearer = HTTPBearer(auto_error=False)
SESSION_COOKIE = "wattready_session"
SESSION_SECONDS = 12 * 60 * 60


def session_digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


class WorkspaceSessions:
    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def initialize(self) -> None:
        with self.storage.connection() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS workspace_sessions (
                    digest TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    email TEXT NOT NULL,
                    expires_at REAL NOT NULL
                )
            """)

    def create(self, owner: str, email: str) -> str:
        token = token_urlsafe(32)
        now = time()
        with self.storage.connection() as connection:
            connection.execute("DELETE FROM workspace_sessions WHERE expires_at <= ?", (now,))
            connection.execute(
                "INSERT INTO workspace_sessions VALUES (?, ?, ?, ?)",
                (session_digest(token), owner, email, now + SESSION_SECONDS),
            )
        return token

    def current(self, token: str | None) -> tuple[str, str] | None:
        if not token:
            return None
        with self.storage.connection() as connection:
            row = connection.execute(
                "SELECT owner, email FROM workspace_sessions WHERE digest = ? AND expires_at > ?",
                (session_digest(token), time()),
            ).fetchone()
        return (row["owner"], row["email"]) if row else None

    def remove(self, token: str | None) -> None:
        if token:
            with self.storage.connection() as connection:
                connection.execute("DELETE FROM workspace_sessions WHERE digest = ?", (session_digest(token),))


def protect_cookie_mutation(request: Request, allowed_origin: str | None) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    # Require a same-origin browser submission for cookie-authenticated mutations.
    if allowed_origin is None or request.headers.get("origin") != allowed_origin:
        raise HTTPException(403, "This request must come from the WattReady workspace.")


def operator_access(
    settings: Settings, storage: Storage, sessions: WorkspaceSessions, allowed_origin: str | None,
):
    def require_operator(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)],
    ) -> str:
        secret = settings.operator_token
        if credentials is not None and secret and len(secret.get_secret_value()) >= 24 and compare_digest(
            credentials.credentials.encode(), secret.get_secret_value().encode()
        ):
            owner = LEGACY_OWNER
        else:
            active = sessions.current(request.cookies.get(SESSION_COOKIE)) if allowed_origin else None
            if active is None:
                if not secret and allowed_origin is None:
                    raise HTTPException(503, "Workspace sign-in is not configured.")
                raise HTTPException(401, "Sign in to access this workspace.",
                                    headers={"WWW-Authenticate": "Bearer"})
            protect_cookie_mutation(request, allowed_origin)
            owner = active[0]

        project_id = request.path_params.get("project_id")
        if project_id is not None:
            try:
                project_uuid = UUID(project_id)
            except ValueError:
                raise HTTPException(422, "Invalid project ID.") from None
            if not storage.has_project(project_uuid, owner=owner):
                raise HTTPException(404, "Project not found.")
        return owner

    return require_operator
