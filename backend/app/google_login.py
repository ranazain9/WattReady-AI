import json
from base64 import urlsafe_b64encode
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from .authorization import (
    SESSION_COOKIE,
    SESSION_SECONDS,
    WorkspaceSessions,
    protect_cookie_mutation,
)
from .config import Settings
from .contracts import WorkspaceSession
from .google_drive import AUTH_URL, TOKEN_URL, USERINFO

LOGIN_COOKIE = "wattready_login_attempt"
LOGIN_TTL = 600
LOGIN_PATH = "/api/v1/auth/google/callback"


class GoogleLogin:
    def __init__(self, settings: Settings, sessions: WorkspaceSessions) -> None:
        self.settings = settings
        self.sessions = sessions
        self.cipher: Fernet | None = None
        self.origin: str | None = None
        redirect = settings.google_login_redirect_uri
        if (
            settings.google_client_id and settings.google_client_secret
            and settings.google_token_encryption_key and redirect
            and (redirect.scheme == "https" or redirect.host in {"localhost", "127.0.0.1"})
            and redirect.path == LOGIN_PATH and not any(
                (redirect.query, redirect.fragment, redirect.username, redirect.password)
            )
        ):
            try:
                self.cipher = Fernet(settings.google_token_encryption_key.get_secret_value())
            except ValueError:
                return
            self.origin = str(redirect).removesuffix(LOGIN_PATH)

    @property
    def secure(self) -> bool:
        return bool(self.origin and self.origin.startswith("https://"))

    def begin(self) -> RedirectResponse:
        if not self.cipher:
            raise HTTPException(503, "Google sign-in is not configured.")
        state, verifier = token_urlsafe(32), token_urlsafe(64)
        challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params = {
            "client_id": self.settings.google_client_id,
            "redirect_uri": str(self.settings.google_login_redirect_uri),
            "response_type": "code",
            "scope": "openid email",
            "prompt": "select_account",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        response = RedirectResponse(f"{AUTH_URL}?{urlencode(params)}", headers={"Cache-Control": "no-store"})
        response.set_cookie(
            LOGIN_COOKIE, self.cipher.encrypt(json.dumps([state, verifier]).encode()).decode(),
            httponly=True, secure=self.secure, samesite="lax", max_age=LOGIN_TTL, path=LOGIN_PATH,
        )
        return response

    def complete(self, state: str, code: str, attempt: str) -> str | None:
        if not self.cipher or not self.settings.google_client_secret or not state or not code or not attempt:
            return None
        expected, verifier = json.loads(self.cipher.decrypt(attempt.encode(), ttl=LOGIN_TTL))
        if not compare_digest(expected, state):
            return None
        with httpx.Client(timeout=8) as client:
            response = client.post(TOKEN_URL, data={
                "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                "client_id": self.settings.google_client_id,
                "client_secret": self.settings.google_client_secret.get_secret_value(),
                "redirect_uri": str(self.settings.google_login_redirect_uri),
            })
            response.raise_for_status()
            access_token = response.json()["access_token"]
            profile = client.get(USERINFO, headers={"Authorization": f"Bearer {access_token}"})
            profile.raise_for_status()
            data = profile.json()
        subject, email = data.get("sub"), data.get("email")
        if not isinstance(subject, str) or not subject or len(subject) > 255:
            return None
        if not isinstance(email, str) or data.get("email_verified") is not True:
            return None
        return self.sessions.create(f"google:{subject}", email)


def register_login_routes(app: FastAPI, login: GoogleLogin) -> None:
    @app.get("/api/v1/auth/session")
    def workspace_session(request: Request, response: Response) -> WorkspaceSession:
        response.headers["Cache-Control"] = "no-store"
        active = login.sessions.current(request.cookies.get(SESSION_COOKIE)) if login.cipher else None
        return WorkspaceSession(google_enabled=login.cipher is not None, email=active[1] if active else None)

    @app.get("/api/v1/auth/google/start", include_in_schema=False)
    def begin() -> RedirectResponse:
        return login.begin()

    @app.get(LOGIN_PATH, include_in_schema=False)
    def callback(request: Request, state: str = "", code: str = "") -> RedirectResponse:
        try:
            token = login.complete(state, code, request.cookies.get(LOGIN_COOKIE, ""))
        except (httpx.HTTPError, InvalidToken, ValueError, KeyError, TypeError):
            token = None
        response = RedirectResponse("/" if token else "/?signin=failed", headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        })
        response.delete_cookie(LOGIN_COOKIE, path=LOGIN_PATH, httponly=True,
                               secure=login.secure, samesite="lax")
        if token:
            login.sessions.remove(request.cookies.get(SESSION_COOKIE))
            response.set_cookie(SESSION_COOKIE, token, secure=login.secure, httponly=True,
                                samesite="lax", max_age=SESSION_SECONDS)
        return response

    @app.post("/api/v1/auth/logout", status_code=204)
    def logout(request: Request, response: Response) -> None:
        protect_cookie_mutation(request, login.origin)
        login.sessions.remove(request.cookies.get(SESSION_COOKIE))
        response.delete_cookie(SESSION_COOKIE, secure=login.secure, httponly=True, samesite="lax")
