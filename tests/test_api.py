import json
import sqlite3
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.app.config import Settings
from backend.app.main import create_app

TEST_TOKEN = "synthetic-test-workspace-token"
TEST_AUTH = {"Authorization": f"Bearer {TEST_TOKEN}"}
SAMPLE_PDF = b"%PDF-1.7\nsynthetic upload fixture\n"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "data" / "wattready.sqlite3", max_upload_bytes=40,
        operator_token=SecretStr(TEST_TOKEN),
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), headers=TEST_AUTH) as test_client:
        yield test_client


def create_project(client: TestClient, name: str) -> dict:
    response = client.post("/api/v1/projects", json={"name": name, "jurisdiction": "Test district"})
    assert response.status_code == 201
    return response.json()


def test_health_checks_the_database(client: TestClient, settings: Settings) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

    with sqlite3.connect(settings.database_path) as connection:
        connection.execute("DROP TABLE projects")
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_project_round_trip_pagination_and_restart(settings: Settings) -> None:
    with TestClient(create_app(settings), headers=TEST_AUTH) as client:
        assert client.get("/api/v1/projects").json() == {"items": [], "next_offset": None}
        first = create_project(client, "  First array  ")
        second = create_project(client, "Second array")

    assert first["name"] == "First array"
    assert first["utility_name"] is None
    with TestClient(create_app(settings), headers=TEST_AUTH) as client:
        assert client.get("/api/v1/projects?limit=1").json() == {
            "items": [second],
            "next_offset": 1,
        }
        assert client.get("/api/v1/projects?limit=1&offset=1").json() == {
            "items": [first],
            "next_offset": None,
        }


def test_invalid_project_and_query(client: TestClient) -> None:
    assert client.post("/api/v1/projects", json={
        "name": "  ", "jurisdiction": "Test district", "unexpected": True,
    }).status_code == 422
    assert client.get("/api/v1/projects?limit=101").status_code == 422
    assert client.get("/api/v1/projects?offset=-1").status_code == 422


def test_upload_is_atomic_and_quarantined(client: TestClient, settings: Settings) -> None:
    project = create_project(client, "Roof array")
    path = f"/api/v1/projects/{project['id']}/documents"
    response = client.post(path, content=SAMPLE_PDF, headers={
        "Content-Type": "application/pdf",
        "Content-Disposition": 'attachment; filename="../../escape.pdf"',
    })
    assert response.status_code == 201
    receipt = response.json()
    assert receipt["status"] == "quarantined"
    assert receipt["sha256"] == sha256(SAMPLE_PDF).hexdigest()
    assert receipt["size_bytes"] == len(SAMPLE_PDF)
    assert receipt["project_id"] == project["id"]
    assert "payload" not in receipt and "filename" not in receipt
    assert client.get(f"{path}/{receipt['id']}").status_code == 404

    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT id, status, payload FROM documents").fetchall() == [
            (receipt["id"], "quarantined", SAMPLE_PDF),
        ]
    assert list(settings.database_path.parent.iterdir()) == [settings.database_path]


@pytest.mark.parametrize(
    ("headers", "content", "status"),
    [
        ({"Content-Type": "text/plain"}, SAMPLE_PDF, 415),
        ({"Content-Type": "application/pdf", "Content-Encoding": "gzip"}, SAMPLE_PDF, 415),
        ({"Content-Type": "application/pdf", "Content-Length": "invalid"}, SAMPLE_PDF, 400),
        ({"Content-Type": "application/pdf"}, b"not a pdf", 415),
        ({"Content-Type": "application/pdf"}, SAMPLE_PDF * 2, 413),
    ],
)
def test_rejected_uploads_leave_no_record(
    client: TestClient, settings: Settings, headers: dict[str, str], content: bytes, status: int
) -> None:
    project = create_project(client, "Roof array")
    response = client.post(
        f"/api/v1/projects/{project['id']}/documents", content=content, headers=headers
    )
    assert response.status_code == status
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT count(*) FROM documents").fetchone() == (0,)


def test_chunked_body_respects_actual_size(client: TestClient, settings: Settings) -> None:
    project = create_project(client, "Roof array")
    path = f"/api/v1/projects/{project['id']}/documents"
    assert client.post(
        path, content=iter([SAMPLE_PDF, b"x" * settings.max_upload_bytes]),
        headers={"Content-Type": "application/pdf"},
    ).status_code == 413
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT count(*) FROM documents").fetchone() == (0,)


def test_unknown_project_cannot_receive_upload(client: TestClient) -> None:
    response = client.post(f"/api/v1/projects/{uuid4()}/documents", content=SAMPLE_PDF, headers={
        "Content-Type": "application/pdf",
    })
    assert response.status_code == 404


def test_config_resolves_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WATTREADY_DATABASE_PATH", str(tmp_path / "configured.sqlite3"))
    monkeypatch.setenv("WATTREADY_MAX_UPLOAD_BYTES", "100")
    settings = Settings(_env_file=None)
    assert settings.database_path == tmp_path / "configured.sqlite3"
    assert settings.max_upload_bytes == 100


def test_structured_log_redacts_project_data(
    capsys: pytest.CaptureFixture, settings: Settings
) -> None:
    with TestClient(create_app(settings), headers=TEST_AUTH) as client:
        project = create_project(client, "Do not log this name")
    record = json.loads(capsys.readouterr().err.splitlines()[-1])
    assert record["event"] == "request_completed"
    assert record["method"] == "POST"
    assert record["route"] == "/api/v1/projects"
    assert record["status"] == 201
    assert record["duration_ms"] >= 0
    assert project["name"] not in json.dumps(record)


def test_shared_openapi_snapshot(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert schema == json.loads(Path("docs/openapi.json").read_text())
    assert set(schema["components"]["schemas"]) >= {
        "SolarProject", "UploadedDocument", "EquipmentSpecification", "RegulatoryRequirement",
        "ValidationIssue", "AgentInvestigationEvent", "HumanApprovalRequest",
        "ApplicationReadinessReport",
    }
