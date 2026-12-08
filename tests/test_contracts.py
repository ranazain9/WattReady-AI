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
