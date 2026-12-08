from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.app import preflight_worker, storage
from backend.app.config import Settings
from backend.app.contracts import ProjectCreate, UploadedDocument
from backend.app.main import create_app

TOKEN = "synthetic-automatic-preflight-test-token"
PACKET = Path("frontend/public/wattready-demo.pdf").read_bytes()
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def enqueue(store: storage.Storage) -> UploadedDocument:
    project = store.create_project(
        ProjectCreate(name="Synthetic packet", jurisdiction="New York", utility_name="Con Edison")
    )
    document = UploadedDocument(
        id=uuid4(), project_id=project.id, media_type="application/pdf",
        size_bytes=len(PACKET), sha256=sha256(PACKET).hexdigest(),
        status="quarantined", uploaded_at=datetime.now(UTC),
    )
    return store.store_document(
        document, bytearray(PACKET), quota_bytes=2 * len(PACKET), automatic_preflight=True
    )


def report_when_ready(client: TestClient, path: str) -> dict:
    deadline = monotonic() + 8
    while monotonic() < deadline:
        response = client.get(f"{path}/status")
        assert response.status_code == 200
        status = response.json()["status"]
        if status == "complete":
            report = client.get(path)
            assert report.status_code == 200
            return report.json()
        assert status in {"queued", "running"}
        sleep(0.05)
    pytest.fail("Background preflight did not finish")


def test_pdf_upload_starts_review_without_manual_post(tmp_path: Path) -> None:
    settings = Settings(database_path=tmp_path / "review.db", operator_token=SecretStr(TOKEN))
    with TestClient(create_app(settings), headers=AUTH) as client:
        project = client.post("/api/v1/projects", json={
            "name": "Synthetic automatic review", "jurisdiction": "New York",
            "utility_name": "Con Edison",
        }).json()
        documents_path = f"/api/v1/projects/{project['id']}/documents"
        headers = {"Content-Type": "application/pdf"}
        upload = client.post(documents_path, content=PACKET, headers=headers)
        assert upload.status_code == 201
        receipt = upload.json()
        assert client.post(documents_path, content=PACKET, headers=headers).json() == receipt
        path = f"{documents_path}/{receipt['id']}/review"
        report = report_when_ready(client, path)
        assert report["facts"]["calculated_dc_kw"] == "4.92"
        assert report["decision"] is None
        assert [check["outcome"] for check in report["checks"]] == ["fail", "unknown", "unknown"]
        assert client.get(f"{path}/status").json() == {"status": "complete", "attempts": 1}
        assert client.get(
            f"/api/v1/projects/{uuid4()}/documents/{receipt['id']}/review/status"
        ).status_code == 404
        assert client.get(f"{path}/status", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_restart_recovers_a_claim_and_ignores_stale_completion(tmp_path: Path, monkeypatch) -> None:
    now = 100.0
    monkeypatch.setattr(storage, "time", lambda: now)
    database = tmp_path / "review.db"
    original = storage.Storage(database)
    original.initialize()
    document = enqueue(original)
    old_claim = original.claim_preflight()
    assert old_claim is not None
    assert original.claim_preflight() is None
    now += storage.PREFLIGHT_LEASE_SECONDS + 1

    settings = Settings(database_path=database, operator_token=SecretStr(TOKEN))
    path = f"/api/v1/projects/{document.project_id}/documents/{document.id}/review"
    with TestClient(create_app(settings), headers=AUTH) as client:
        report = report_when_ready(client, path)
        assert client.get(f"{path}/status").json() == {"status": "complete", "attempts": 2}
        project = original.get_project(document.project_id)
        assert project is not None
        stale = preflight_worker.review_packet(project, document.id, PACKET)
        original.save_review(stale, claim=old_claim)
        assert client.get(path).json()["id"] == report["id"]


def test_failures_retry_and_then_stop(tmp_path: Path, monkeypatch) -> None:
    now = 500.0
    monkeypatch.setattr(storage, "time", lambda: now)
    store = storage.Storage(tmp_path / "review.db")
    store.initialize()
    document = enqueue(store)

    def unavailable(*args):
        raise RuntimeError("Synthetic worker failure")

    monkeypatch.setattr(preflight_worker, "review_packet", unavailable)
    for attempts in range(1, storage.MAX_PREFLIGHT_ATTEMPTS + 1):
        assert preflight_worker.process_next_preflight(store)
        status = store.preflight_status(document.project_id, document.id)
        assert status is not None and status.attempts == attempts
        assert status.status == ("failed" if attempts == storage.MAX_PREFLIGHT_ATTEMPTS else "queued")
        assert not preflight_worker.process_next_preflight(store)
        now += 5 * attempts
    assert not preflight_worker.process_next_preflight(store)
    assert store.get_review(document.project_id, document.id) is None


def test_queue_limit_rejects_document_without_partial_write(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(storage, "MAX_PENDING_PREFLIGHTS", 1)
    store = storage.Storage(tmp_path / "review.db")
    store.initialize()
    enqueue(store)
    with pytest.raises(storage.PreflightQueueFull):
        enqueue(store)
    with store.connection() as connection:
        assert connection.execute("SELECT count(*) FROM documents").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM preflight_jobs").fetchone()[0] == 1


def test_worker_cannot_overwrite_manual_review(tmp_path: Path) -> None:
    store = storage.Storage(tmp_path / "review.db")
    store.initialize()
    document = enqueue(store)
    claim = store.claim_preflight()
    project = store.get_project(document.project_id)
    assert claim is not None and project is not None
    manual = preflight_worker.review_packet(project, document.id, PACKET)
    background = manual.model_copy(update={"id": UUID(int=1)})
    store.save_review(manual)
    store.save_review(background, claim=claim)
    result = store.get_review(document.project_id, document.id)
    assert result is not None and result.id == manual.id
