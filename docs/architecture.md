# Architecture and API contracts

The MVP runs as a React client and a FastAPI process with SQLite. The browser uses a same-origin API under `/api/v1`. Vite provides that routing during development. No external services are required.

| Module | Responsibility |
| --- | --- |
| `frontend/src/App.tsx` | Project list, project creation, and PDF intake |
| `frontend/src/api/` | Typed HTTP client, request errors, and generated OpenAPI types |
| `backend/app/main.py` | API routes, health, structured request logging, and schema publication |
| `backend/app/config.py` | Environment and local developer configuration |
| `backend/app/storage.py` | Parameterized SQLite queries and transaction boundaries |
| `backend/app/uploads.py` | Bounded PDF intake and quarantine receipts |
| `backend/app/authorization.py` | Single-operator bearer authorization |
| `backend/app/review.py` and `pdf_worker.py` | Bounded text extraction, evidence capture, and deterministic preflight checks |
| `backend/app/preflight_worker.py` | Runs queued reviews with leased claims and bounded retries |
| `backend/app/review_routes.py` | Review execution, persisted snapshots, and append-only decisions |
| `backend/app/contracts.py` | Versioned Pydantic models and evidence references |

## Implemented routes

| Method and path | Behavior |
| --- | --- |
| `GET /api/v1/health` | Returns 200 when the project table is readable and 503 when storage is unavailable |
| `POST /api/v1/projects` | Creates a project from `name`, `jurisdiction`, and optional `utility_name` |
| `GET /api/v1/projects` | Returns a page of newest-first projects with `next_offset`. Use `limit` (1–100, default 25) and `offset` (default 0) |
| `POST /api/v1/projects/{project_id}/documents` | Accepts a raw PDF body with `Content-Type: application/pdf` and returns a quarantine receipt |

The upload endpoint checks that the project exists, the media type is accepted, and a recognizable PDF header is present. It enforces the size limit against incoming bytes even without a Content-Length header. Extra declared size fails early. SQLite stores bytes and metadata in a single transaction with a generated document ID and SHA-256 digest. The API provides a receipt without a download URL. Header validation is a format gate. Exact repeats return the original receipt within a project. A SQLite write transaction serializes digest lookup, quota enforcement, and insertion. Intake admits three concurrent uploads per process, with per-request byte and read-time limits. Project routes require a bearer token. The unauthenticated health route exposes only storage status.

| Method and path | Behavior |
| --- | --- |
| `GET /api/v1/projects/{project_id}/documents` | Lists document receipts without PDF bytes |
| `POST /api/v1/projects/{project_id}/documents/{document_id}/review` | Runs preflight once and stores a snapshot, or returns the existing snapshot |
| `GET /api/v1/projects/{project_id}/documents/{document_id}/review/status` | Returns the job state and attempt count |
| `GET /api/v1/projects/{project_id}/documents/{document_id}/review` | Returns the saved review and current operator decision |
| `POST /api/v1/projects/{project_id}/documents/{document_id}/review/decision` | Records one acknowledgment or request for changes. Identical retries return the saved decision |

## Background preflight

Intake saves the new PDF and queues its job within the same SQLite transaction. Duplicate uploads reuse the existing receipt and job. Older receipts are queued only when re-uploaded, preserving the manual review path for previously stored PDFs. The pending queue accepts up to 100 jobs.

An in-process worker leases one job at a time. It atomically saves the report and completes its job. An expired lease can be reclaimed, while its old worker can no longer commit a result. Unexpected processing failures retry with a short delay and stop after three attempts. A separate manual preflight action remains available for unqueued or failed jobs.

Browser polling reports progress but does not drive execution. The worker depends on a running backend and a retained SQLite file. For continuous service, host both on an always-on deployment with persistent storage.

## Preflight scope

The extraction worker reads text only. It caps review to 12 pages and 4,000 extracted characters per page, with process memory and CPU limits, an eight-second wall-clock deadline, and at most two concurrent workers per process. The PDF itself remains quarantined. The worker runs as the application OS user. A separate sandbox and malware scanning are required before reviewing real customer documents.

The deterministic capacity check reads explicit `Module count`, `Module rating` in watts, and `Declared DC capacity` in kilowatts. It cites the matching page and computes DC capacity using decimal arithmetic. Missing or conflicting values are unknown, and unreadable or image-only packets require manual review.

For a project entered as Con Edison in New York, with the PDF explicitly labeled `Application type: inverter-based solar PV`, the report cites the NYS DPS [Standardized Interconnection Requirements effective October 1, 2026](https://dps.ny.gov/nys-standardized-interconnection-requirements-effective-october-1-2026). Appendix F, printed page 1, requests a copy of the certificate of compliance referencing UL 1741. An absent text reference prompts a packet review. A text reference also stays unknown pending human verification of the actual certificate and equipment match. The source PDF SHA-256 at retrieval was `08be792bbdcb925761593cfe1f82d6188218e150f03a0880c143592f6861527e`. The workflow makes no general readiness decision.

## Shared record interfaces

| Schema | Contract |
| --- | --- |
| `SolarProject` | Project ID, name, jurisdiction, optional utility, and creation timestamp |
| `UploadedDocument` | Project association, document ID, quarantine status, media type, byte count, digest, and upload timestamp |
| `EquipmentSpecification` | Equipment category, manufacturer, model, optional watt rating, and evidence |
| `RegulatoryRequirement` | Jurisdiction, authority, requirement text, and a source citation |
| `ValidationIssue` | Project, optional requirement, severity, issue description, and available evidence |
| `AgentInvestigationEvent` | Project, timestamp, investigation stage, outcome, summary, and available evidence |
| `HumanApprovalRequest` | Project, requested action, timestamp, decision status, and available evidence |
| `ApplicationReadinessReport` | Project, timestamp, cited requirement findings, and references to validation issues and pending approvals |

Evidence identifies either a document and one-based page number or a versioned source with URL, retrieval time, clause, and page or section. Both carry an excerpt. Requirements marked `met` or `unmet` require evidence. An `unknown` finding can record the reason evidence is missing. Later workflows must resolve references against the project and verify source provenance.

FastAPI publishes these models at `/openapi.json`, including the future contracts. The checked-in snapshot supports generating the frontend types without a running server. From the repository root:

```sh
uv run --locked python -m backend.export_openapi > docs/openapi.json
npm --prefix frontend run generate:api
```

## MVP limits

- The demo covers a text-based DC consistency check, one sourced certificate follow-up, and an operator acknowledgment or request for changes. The rest of the utility checklist, OCR, equipment-certificate matching, and multi-step agent investigation are outside this scope.
- Keep the single-operator MVP private and use synthetic files. A customer deployment requires per-user authorization, tenant isolation, ingress limits, worker isolation, scanning, and retention controls.
- The public report contract should remain provisional until downstream criteria and reference checks are implemented. The current export is a packet preflight snapshot.
- SQLite startup creates the initial schema and targets one local deployment. Schema migrations, backups, and a scalable storage policy are deployment work. Offset-based paging can shift when new projects are inserted.
