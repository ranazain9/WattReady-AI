from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pypdf import PdfReader, PdfWriter

from backend.app.config import Settings
from backend.app.main import create_app

FIXTURE = Path("frontend/public/wattready-demo.pdf")
TOKEN = "synthetic-test-workspace-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "review.db", operator_token=SecretStr(TOKEN),
        automatic_preflight=False,
    )


def project_documents(client: TestClient) -> str:
    response = client.post("/api/v1/projects", json={
        "name": "Synthetic packet", "jurisdiction": "New York", "utility_name": "Con Edison",
    })
    assert response.status_code == 201
    return f"/api/v1/projects/{response.json()['id']}/documents"


def upload(client: TestClient, path: str, body: bytes):
    return client.post(path, headers={"Content-Type": "application/pdf"}, content=body)


def pdf_with_replacement(old: bytes, replacement: bytes) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(FIXTURE))
    page = writer.pages[0]
    contents = page.get_contents()
    original = contents.get_data()
    assert old in original
    contents.set_data(original.replace(old, replacement))
    page.replace_contents(contents)
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


def test_private_data_routes_require_operator_token(settings: Settings) -> None:
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/projects").status_code == 401
        assert client.post("/api/v1/projects", json={}).status_code == 401
        assert client.get("/api/v1/projects", headers={"Authorization": "Bearer wrong"}).status_code == 401
    with TestClient(create_app(settings.model_copy(update={"operator_token": None}))) as client:
        assert client.get("/api/v1/projects", headers=AUTH).status_code == 503


def test_upload_retries_are_deduplicated_within_project(settings: Settings) -> None:
    body = FIXTURE.read_bytes()
    with TestClient(create_app(settings), headers=AUTH) as client:
        first_path = project_documents(client)
        second_path = project_documents(client)
        first = upload(client, first_path, body)
        retry = upload(client, first_path, body)
        other = upload(client, second_path, body)
        assert first.status_code == retry.status_code == other.status_code == 201
        assert first.json() == retry.json()
        assert first.json()["id"] != other.json()["id"]
        assert client.get(first_path).json() == [first.json()]
        assert client.post(f"{second_path}/{first.json()['id']}/review").status_code == 404


def test_quota_blocks_additional_documents_but_allows_existing_receipt(settings: Settings) -> None:
    body = FIXTURE.read_bytes()
    settings = settings.model_copy(update={"storage_quota_bytes": len(body)})
    with TestClient(create_app(settings), headers=AUTH) as client:
        path = project_documents(client)
        accepted = upload(client, path, body)
        assert accepted.status_code == 201
        assert upload(client, path, body).json() == accepted.json()
        assert upload(client, path, body + b"\n").status_code == 507


def test_review_and_decision_are_persisted_without_claiming_approval(settings: Settings) -> None:
    with TestClient(create_app(settings), headers=AUTH) as client:
        path = project_documents(client)
        receipt = upload(client, path, FIXTURE.read_bytes()).json()
        review_path = f"{path}/{receipt['id']}/review"
        assert client.get(review_path).status_code == 404
        response = client.post(review_path)
        assert response.status_code == 200
        review = response.json()
        assert review["facts"]["module_count"] == 12
        assert review["facts"]["calculated_dc_kw"] == "4.92"
        assert {item["page_number"] for item in review["facts"]["evidence"]} == {1}
        assert [(item["kind"], item["outcome"]) for item in review["checks"]] == [
            ("dc_capacity", "fail"), ("ul1741_certificate", "unknown"),
            ("utility_requirements", "unknown"),
        ]
        assert review["checks"][1]["source"]["document_version"].endswith("October 1, 2026")
        submission = {"outcome": "needs_changes", "note": "Confirm the declared DC capacity."}
        decision = client.post(f"{review_path}/decision", json=submission)
        assert decision.status_code == 200
        assert decision.json()["decision"]["reviewer"] == "workspace_operator"
        assert client.post(f"{review_path}/decision", json=submission).json() == decision.json()
        assert client.post(f"{review_path}/decision", json={
            "outcome": "acknowledged", "note": "New decision",
        }).status_code == 409
    with TestClient(create_app(settings), headers=AUTH) as client:
        assert client.get(review_path).json() == decision.json()
        assert client.post(review_path).json() == decision.json()


@pytest.mark.parametrize(("new_value", "expected"), [
    (b"(Declared DC capacity: 4.92 kW)", "pass"),
    (b"(Narrative supplied without a declared value)", "unknown"),
    (b"(Declared DC capacity: 4.92 kW) Tj 0 -22 Td (Module count: 14)", "unknown"),
])
def test_dc_capacity_benchmark(settings: Settings, new_value: bytes, expected: str) -> None:
    body = pdf_with_replacement(b"(Declared DC capacity: 5.2 kW)", new_value)
    with TestClient(create_app(settings), headers=AUTH) as client:
        path = project_documents(client)
        receipt = upload(client, path, body).json()
        review = client.post(f"{path}/{receipt['id']}/review").json()
        assert review["checks"][0]["outcome"] == expected
        assert review["checks"][-1]["outcome"] == "unknown"


def test_image_only_or_unreadable_packet_stays_unknown(settings: Settings) -> None:
    writer = PdfWriter()
    writer.add_blank_page(600, 800)
    result = BytesIO()
    writer.write(result)
    with TestClient(create_app(settings), headers=AUTH) as client:
        path = project_documents(client)
        for body in (result.getvalue(), b"%PDF-1.7\ninvalid fixture"):
            receipt = upload(client, path, body).json()
            review = client.post(f"{path}/{receipt['id']}/review").json()
            assert {check["outcome"] for check in review["checks"]} == {"unknown"}


def test_text_reference_and_off_scope_cannot_pass_utility_review(settings: Settings) -> None:
    body = pdf_with_replacement(
        b"(Application type: inverter-based solar PV)",
        b"(Application type: inverter-based solar PV) Tj 0 -22 Td "
        b"(UL 1741 certificate reference: synthetic reference)",
    )
    with TestClient(create_app(settings), headers=AUTH) as client:
        path = project_documents(client)
        receipt = upload(client, path, body).json()
        review = client.post(f"{path}/{receipt['id']}/review").json()
        assert review["checks"][1]["outcome"] == "unknown"
        assert "reference was found" in review["checks"][1]["message"]

        response = client.post("/api/v1/projects", json={
            "name": "Outside rule scope", "jurisdiction": "Oregon", "utility_name": "Con Edison",
        })
        path = f"/api/v1/projects/{response.json()['id']}/documents"
        receipt = upload(client, path, body).json()
        review = client.post(f"{path}/{receipt['id']}/review").json()
        assert [check["kind"] for check in review["checks"]] == ["dc_capacity", "utility_requirements"]
        assert client.post(f"{path}/{uuid4()}/review").status_code == 404
