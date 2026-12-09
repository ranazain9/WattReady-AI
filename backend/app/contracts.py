from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
)

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(Contract):
    name: ShortText
    jurisdiction: ShortText
    utility_name: ShortText | None = None


class SolarProject(ProjectCreate):
    id: UUID
    created_at: AwareDatetime


class ProjectPage(Contract):
    items: list[SolarProject]
    next_offset: int | None


class UploadedDocument(Contract):
    id: UUID
    project_id: UUID
    media_type: Literal["application/pdf"]
    size_bytes: Annotated[int, Field(gt=0)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    status: Literal["quarantined"]
    uploaded_at: AwareDatetime


class DocumentEvidence(Contract):
    kind: Literal["document"]
    document_id: UUID
    page_number: Annotated[int, Field(ge=1)]
    excerpt: Description


class SourceEvidence(Contract):
    kind: Literal["source"]
    url: HttpUrl
    retrieved_at: AwareDatetime
    document_version: ShortText
    clause: ShortText
    page_or_section: ShortText
    excerpt: Description


Evidence = Annotated[DocumentEvidence | SourceEvidence, Field(discriminator="kind")]
EvidenceList = Annotated[list[Evidence], Field(min_length=1)]


class EquipmentSpecification(Contract):
    id: UUID
    project_id: UUID
    category: Literal["module", "inverter", "battery", "other"]
    manufacturer: ShortText
    model_number: ShortText
    rated_power_w: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None
    evidence: EvidenceList


class RegulatoryRequirement(Contract):
    id: UUID
    jurisdiction: ShortText
    authority: ShortText
    description: Description
    source: SourceEvidence


class ValidationIssue(Contract):
    id: UUID
    project_id: UUID
    requirement_id: UUID | None = None
    severity: Literal["info", "warning", "blocking"]
    description: Description
    evidence: list[Evidence]


class AgentInvestigationEvent(Contract):
    id: UUID
    project_id: UUID
    recorded_at: AwareDatetime
    stage: ShortText
    outcome: Literal["started", "completed", "blocked"]
    summary: Description
    evidence: list[Evidence]


class HumanApprovalRequest(Contract):
    id: UUID
    project_id: UUID
    requested_at: AwareDatetime
    action: Description
    status: Literal["pending", "approved", "rejected"]
    evidence: list[Evidence]


class CitedFinding(Contract):
    requirement_id: UUID
    outcome: Literal["met", "unmet"]
    evidence: EvidenceList


class UnknownFinding(Contract):
    requirement_id: UUID
    outcome: Literal["unknown"]
    reason: Description
    evidence: list[Evidence] = Field(default_factory=list)


ReadinessFinding = Annotated[CitedFinding | UnknownFinding, Field(discriminator="outcome")]


class ApplicationReadinessReport(Contract):
    id: UUID
    project_id: UUID
    generated_at: AwareDatetime
    findings: Annotated[list[ReadinessFinding], Field(min_length=1)]
    validation_issue_ids: list[UUID]
    pending_approval_ids: list[UUID]


class Health(Contract):
    status: Literal["ok", "unavailable"]


class ApiProblem(Contract):
    detail: str


FUTURE_CONTRACTS = (
    EquipmentSpecification,
    RegulatoryRequirement,
    ValidationIssue,
    AgentInvestigationEvent,
    HumanApprovalRequest,
    ApplicationReadinessReport,
)


class ExtractedArrayFacts(Contract):
    module_count: int | None
    module_rating_w: str | None
    declared_dc_kw: str | None
    calculated_dc_kw: str | None
    evidence: list[DocumentEvidence]


class PacketCheck(Contract):
    kind: Literal["dc_capacity", "utility_requirements", "ul1741_certificate"]
    outcome: Literal["pass", "fail", "unknown"]
    message: Description
    source: SourceEvidence | None = None


class ReviewDecisionInput(Contract):
    outcome: Literal["acknowledged", "needs_changes"]
    note: Description


class ReviewDecision(ReviewDecisionInput):
    decided_at: AwareDatetime
    reviewer: Literal["workspace_operator"]


class PacketReview(Contract):
    id: UUID
    document_id: UUID
    project_id: UUID
    reviewed_at: AwareDatetime
    facts: ExtractedArrayFacts
    checks: list[PacketCheck]
    decision: ReviewDecision | None = None


class PreflightStatus(Contract):
    status: Literal["not_queued", "queued", "running", "complete", "failed"]
    attempts: int = 0


class GoogleDriveConnect(Contract):
    project_id: UUID
    folder_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{5,128}$")]


class GoogleDriveAuthorization(Contract):
    authorization_url: HttpUrl


class GoogleDriveStatus(Contract):
    status: Literal["unconfigured", "disconnected", "connected", "sync_error", "reauthorize"]
    project_id: UUID | None = None
    folder_name: str | None = None
    last_scan_at: AwareDatetime | None = None


class WorkspaceSession(Contract):
    google_enabled: bool
    email: str | None = None
