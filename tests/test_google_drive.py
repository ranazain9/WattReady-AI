from asyncio import Event
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.app import google_drive
from backend.app.config import Settings
from backend.app.contracts import GoogleDriveConnect, ProjectCreate
from backend.app.drive_storage import DriveStore
from backend.app.main import create_app
from backend.app.storage import Storage

PACKET = Path("frontend/public/wattready-demo.pdf").read_bytes()
AUTH = {"Authorization": "Bearer synthetic-drive-workspace-token"}
FOLDER = "synthetic-folder"
FILE = "synthetic-file"
REFRESH = "synthetic-google-refresh-token"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "test.db",
        operator_token=SecretStr(AUTH["Authorization"].removeprefix("Bearer ")),
        google_client_id="synthetic-client-id",
        google_client_secret=SecretStr("synthetic-google-secret"),
        google_redirect_uri="https://testserver/api/v1/drive/callback",
        google_token_encryption_key=SecretStr(Fernet.generate_key().decode()),
    )


def install_google_mock(monkeypatch: pytest.MonkeyPatch, *, outside_folder: bool = False) -> dict:
    state = {"exchange": 0, "download": 0, "revoked": False}
    real_client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                state["exchange"] += 1
                assert form["code"] == ["synthetic-google-code"]
                assert len(form["code_verifier"][0]) >= 43
            elif state["revoked"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={
                "access_token": "synthetic-google-access-token",
                "refresh_token": REFRESH, "scope": google_drive.SCOPE,
            })

        assert request.url.host == "www.googleapis.com"
        assert request.headers["Authorization"] == "Bearer synthetic-google-access-token"
        if request.url.path.endswith(f"/{FOLDER}"):
            return httpx.Response(200, json={
                "id": FOLDER, "name": "Synthetic intake folder", "mimeType": google_drive.FOLDER_MIME,
            })
        if request.url.path.endswith("/files"):
            assert request.url.params["q"] == (
                f"'{FOLDER}' in parents and mimeType = 'application/pdf' and trashed = false"
            )
            return httpx.Response(200, json={"files": [{
                "id": FILE, "mimeType": "application/pdf", "version": "1", "size": str(len(PACKET)),
            }]})
        assert request.url.path.endswith(f"/{FILE}")
        if request.url.params.get("alt") == "media":
            state["download"] += 1
            return httpx.Response(200, content=PACKET)
        return httpx.Response(200, json={
            "id": FILE, "mimeType": "application/pdf", "version": "1",
            "parents": ["other-folder"] if outside_folder else [FOLDER],
        })

    monkeypatch.setattr(
        google_drive.httpx, "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    return state


def authorize(drive: google_drive.GoogleDrive, project_id) -> str:
    url = drive.authorize(GoogleDriveConnect(project_id=project_id, folder_id=FOLDER))
    return parse_qs(urlsplit(url).query)["state"][0]


def test_connect_scopes_state_and_automatically_imports(
    settings: Settings, monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = install_google_mock(monkeypatch)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/drive").status_code == 401
        assert client.post("/api/v1/drive/connect", json={}).status_code == 401
        project = client.post("/api/v1/projects", headers=AUTH, json={
            "name": "Synthetic Google Drive review", "jurisdiction": "New York",
            "utility_name": "Con Edison",
        }).json()
        connection = client.post("/api/v1/drive/connect", headers=AUTH, json={
            "project_id": project["id"], "folder_id": FOLDER,
        })
        assert connection.status_code == 200
        url = urlsplit(connection.json()["authorization_url"])
        params = parse_qs(url.query)
        assert url.hostname == "accounts.google.com"
        assert params["access_type"] == ["offline"]
        assert params["scope"] == [google_drive.SCOPE]
        assert params["code_challenge_method"] == ["S256"]
        assert "client_secret" not in params
        callback = {"state": params["state"][0], "code": "synthetic-google-code"}
        assert client.get("/api/v1/drive/callback", params=callback).status_code == 200
        assert client.get("/api/v1/drive/callback", params=callback).status_code == 400
        assert provider["exchange"] == 1

        path = f"/api/v1/projects/{project['id']}/documents"
        deadline = monotonic() + 8
        while monotonic() < deadline:
            documents = client.get(path, headers=AUTH).json()
            if documents:
                assert len(documents) == 1
                report = client.get(f"{path}/{documents[0]['id']}/review", headers=AUTH)
                if report.status_code == 200:
                    break
            sleep(0.05)
        else:
            pytest.fail("Drive PDF was not processed automatically")
        assert provider["download"] == 1
        assert documents[0]["sha256"] == sha256(PACKET).hexdigest()
        assert report.json()["facts"]["calculated_dc_kw"] == "4.92"
        status = client.get("/api/v1/drive", headers=AUTH).json()
        assert status["folder_name"] == "Synthetic intake folder"
        assert all("token" not in key for key in status)
        with Storage(settings.database_path).connection() as database:
            token = database.execute("SELECT encrypted_refresh_token FROM drive_connections").fetchone()[0]
            assert REFRESH.encode() not in token
        assert client.delete("/api/v1/drive", headers=AUTH).json()["status"] == "disconnected"
        assert client.get(path, headers=AUTH).json() == documents


def test_deduplicates_rescans_and_rejects_import_after_disconnect(
    settings: Settings, monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = install_google_mock(monkeypatch)
    database = Storage(settings.database_path)
    database.initialize()
    store = DriveStore(database)
    store.initialize()
    drive = google_drive.GoogleDrive(store, settings)
    project = database.create_project(ProjectCreate(name="Synthetic auto intake", jurisdiction="New York"))
    assert drive.complete(authorize(drive, project.id), "synthetic-google-code")
    connection = store.current()
    assert connection
    drive.scan(connection, Event())
    drive.scan(connection, Event())
    assert provider["download"] == 1
    assert len(database.list_documents(project.id, 0)) == 1
    pending = authorize(drive, project.id)
    store.disconnect()
    assert not drive.complete(pending, "synthetic-google-code")
    assert not store.save_pdf(connection, FILE, "2", bytearray(PACKET), settings.storage_quota_bytes)


def test_pdf_moved_outside_the_folder_is_never_imported(settings: Settings, monkeypatch) -> None:
    provider = install_google_mock(monkeypatch, outside_folder=True)
    database = Storage(settings.database_path)
    database.initialize()
    store = DriveStore(database)
    store.initialize()
    drive = google_drive.GoogleDrive(store, settings)
    project = database.create_project(ProjectCreate(name="Synthetic folder check", jurisdiction="New York"))
    assert drive.complete(authorize(drive, project.id), "synthetic-google-code")
    connection = store.current()
    assert connection
    drive.scan(connection, Event())
    assert provider["download"] == 0
    assert database.list_documents(project.id, 0) == []
    provider["revoked"] = True
    with pytest.raises(google_drive.GoogleDriveError) as error:
        drive.scan(connection, Event())
    assert error.value.reauthorize
