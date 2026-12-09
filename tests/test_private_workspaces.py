from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.app import google_drive, google_login
from backend.app.config import Settings
from backend.app.main import create_app

ORIGIN = "https://testserver"
ORIGIN_HEADER = {"Origin": ORIGIN}
PACKET = Path("frontend/public/wattready-demo.pdf").read_bytes()
LEGACY = {"Authorization": "Bearer synthetic-legacy-workspace-token"}


def configure(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "workspaces.db",
        operator_token=SecretStr(LEGACY["Authorization"].removeprefix("Bearer ")),
        google_client_id="synthetic-oauth-client",
        google_client_secret=SecretStr("synthetic-oauth-secret"),
        google_token_encryption_key=SecretStr(Fernet.generate_key().decode()),
        google_redirect_uri=f"{ORIGIN}/api/v1/drive/callback",
        google_login_redirect_uri=f"{ORIGIN}/api/v1/auth/google/callback",
    )


def google_mock(monkeypatch) -> None:
    real_client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            payload = parse_qs(request.content.decode())
            if payload["grant_type"] == ["refresh_token"]:
                user = payload["refresh_token"][0].removeprefix("refresh-")
            else:
                user = payload["code"][0]
                assert len(payload["code_verifier"][0]) >= 43
            return httpx.Response(200, json={
                "access_token": f"access-{user}",
                "refresh_token": f"refresh-{user}",
                "scope": f"openid email {google_drive.SCOPE}",
            })
        user = request.headers["Authorization"].removeprefix("Bearer access-")
        if request.url.host == "openidconnect.googleapis.com":
            return httpx.Response(200, json={
                "sub": user, "email": f"{user}@example.test", "email_verified": True,
            })
        assert request.url.host == "www.googleapis.com"
        if request.url.path.endswith("/files"):
            return httpx.Response(200, json={"files": []})
        return httpx.Response(200, json={
            "id": f"folder-{user}", "name": f"Folder for {user}", "mimeType": google_drive.FOLDER_MIME,
        })

    monkeypatch.setattr(
        google_login.httpx, "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )


def login(client: TestClient, name: str) -> str:
    response = client.get("/api/v1/auth/google/start", follow_redirects=False)
    assert response.status_code == 307
    url = urlsplit(response.headers["Location"])
    assert url.hostname == "accounts.google.com"
    params = parse_qs(url.query)
    assert params["scope"] == ["openid email"]
    assert params["code_challenge_method"] == ["S256"]
    assert "HttpOnly" in response.headers["Set-Cookie"]
    callback = client.get("/api/v1/auth/google/callback", params={
        "state": params["state"][0], "code": name,
    }, follow_redirects=False)
    assert callback.headers["Location"] == "/"
    assert client.get("/api/v1/auth/session").json()["email"] == f"{name}@example.test"
    cookie = next(value for value in callback.headers.get_list("set-cookie") if "wattready_session=" in value)
    assert all(item in cookie for item in ("HttpOnly", "Secure", "SameSite=lax"))
    return client.cookies["wattready_session"]


def test_google_sessions_and_drive_connections_are_private(tmp_path: Path, monkeypatch) -> None:
    google_mock(monkeypatch)
    with TestClient(create_app(configure(tmp_path)), base_url=ORIGIN) as client:
        first_session = login(client, "alice")
        assert client.post("/api/v1/projects", json={"name": "Alice plant", "jurisdiction": "NY"}).status_code == 403
        first = client.post("/api/v1/projects", headers=ORIGIN_HEADER, json={
            "name": "Alice plant", "jurisdiction": "New York",
        }).json()["id"]
        path = f"/api/v1/projects/{first}/documents"
        receipt = client.post(path, content=PACKET, headers={
            **ORIGIN_HEADER, "Content-Type": "application/pdf",
        }).json()
        start = client.post("/api/v1/drive/connect", headers=ORIGIN_HEADER, json={
            "project_id": first, "folder_id": "folder-alice",
        }).json()["authorization_url"]
        pending = parse_qs(urlsplit(start).query)["state"][0]

        second_session = login(client, "bob")
        assert client.get("/api/v1/projects").json()["items"] == []
        assert client.get(path).status_code == 404
        assert client.get(f"{path}/{receipt['id']}/review/status").status_code == 404
        assert client.post("/api/v1/drive/connect", headers=ORIGIN_HEADER, json={
            "project_id": first, "folder_id": "folder-bob",
        }).status_code == 404
        second = client.post("/api/v1/projects", headers=ORIGIN_HEADER, json={
            "name": "Bob plant", "jurisdiction": "New York",
        }).json()["id"]
        authorization = client.post("/api/v1/drive/connect", headers=ORIGIN_HEADER, json={
            "project_id": second, "folder_id": "folder-bob",
        }).json()["authorization_url"]
        second_state = parse_qs(urlsplit(authorization).query)["state"][0]

        # The Google subject is bound to the pending workspace owner.
        wrong = client.get("/api/v1/drive/callback", params={"state": pending, "code": "bob"})
        assert wrong.status_code == 400
        assert "same Google account" in wrong.text
        assert client.get("/api/v1/drive/callback", params={
            "state": second_state, "code": "bob",
        }).status_code == 200
        assert client.get("/api/v1/drive").json()["project_id"] == second

        # Signing into another account replaced the first session. A fresh Alice login
        # still sees only her project and can establish a separate Drive connection.
        assert first_session != second_session
        login(client, "alice")
        assert [item["id"] for item in client.get("/api/v1/projects").json()["items"]] == [first]
        assert client.get("/api/v1/drive").json()["status"] == "disconnected"
        assert client.get("/api/v1/projects", headers=LEGACY).json()["items"] == []
        authorization = client.post("/api/v1/drive/connect", headers=ORIGIN_HEADER, json={
            "project_id": first, "folder_id": "folder-alice",
        }).json()["authorization_url"]
        first_state = parse_qs(urlsplit(authorization).query)["state"][0]
        assert client.get("/api/v1/drive/callback", params={
            "state": first_state, "code": "alice",
        }).status_code == 200
        assert client.get("/api/v1/drive").json()["project_id"] == first
        assert client.delete("/api/v1/drive", headers=ORIGIN_HEADER).json()["status"] == "disconnected"

        login(client, "bob")
        assert client.get("/api/v1/drive").json()["project_id"] == second
        assert client.post("/api/v1/auth/logout", headers=ORIGIN_HEADER).status_code == 204
        assert client.get("/api/v1/projects").status_code == 401


def test_direct_callback_and_unmatched_login_offer_safe_recovery(tmp_path: Path, monkeypatch) -> None:
    google_mock(monkeypatch)
    with TestClient(create_app(configure(tmp_path)), base_url=ORIGIN) as client:
        direct = client.get("/api/v1/drive/callback")
        assert direct.status_code == 400
        assert "choose Connect Google Drive" in direct.text
        assert 'href="/"' in direct.text
        client.get("/api/v1/auth/google/start", follow_redirects=False)
        failed = client.get("/api/v1/auth/google/callback", params={
            "state": "wrong-state", "code": "alice",
        }, follow_redirects=False)
        assert failed.headers["Location"] == "/?signin=failed"
        assert client.get("/api/v1/auth/session").json()["email"] is None
