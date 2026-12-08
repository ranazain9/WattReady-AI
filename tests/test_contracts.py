from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.app.contracts import ApplicationReadinessReport


def test_readiness_findings_require_cited_evidence() -> None:
    finding = {"requirement_id": uuid4(), "outcome": "met", "evidence": []}
    report = {
        "id": uuid4(),
        "project_id": uuid4(),
        "generated_at": datetime.now(UTC),
        "findings": [finding],
        "validation_issue_ids": [],
        "pending_approval_ids": [],
    }
    with pytest.raises(ValidationError, match="evidence"):
        ApplicationReadinessReport.model_validate(report)

    finding["evidence"] = [{
        "kind": "document",
        "document_id": uuid4(),
        "page_number": 1,
        "excerpt": "Synthetic fixture for a page reference.",
    }]
    assert ApplicationReadinessReport.model_validate(report).findings[0].evidence[0].kind == "document"


def test_unknown_finding_can_record_missing_evidence() -> None:
    report = ApplicationReadinessReport.model_validate({
        "id": uuid4(), "project_id": uuid4(), "generated_at": datetime.now(UTC),
        "findings": [{
            "outcome": "unknown", "requirement_id": uuid4(), "reason": "Certificate missing.",
        }],
        "validation_issue_ids": [], "pending_approval_ids": [],
    })
    assert report.findings[0].evidence == []


def test_official_source_requires_explicit_version() -> None:
    from backend.app.contracts import SourceEvidence

    with pytest.raises(ValidationError, match="document_version"):
        SourceEvidence.model_validate({
            "kind": "source", "url": "https://example.org/synthetic-fixture",
            "retrieved_at": datetime.now(UTC), "clause": "Synthetic item",
            "page_or_section": "Page 1", "excerpt": "Synthetic fixture excerpt.",
        })
