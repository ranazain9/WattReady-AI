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
| `backend/app/contracts.py` | Versioned Pydantic models and evidence references |

## Implemented routes

| Method and path | Behavior |
| --- | --- |
| `GET /api/v1/health` | Returns 200 when the project table is readable and 503 when storage is unavailable |
| `POST /api/v1/projects` | Creates a project from `name`, `jurisdiction`, and optional `utility_name` |
| `GET /api/v1/projects` | Returns a page of newest-first projects with `next_offset`. Use `limit` (1–100, default 25) and `offset` (default 0) |
| `POST /api/v1/projects/{project_id}/documents` | Accepts a raw PDF body with `Content-Type: application/pdf` and returns a quarantine receipt |

The upload endpoint checks that the project exists, the media type is accepted, and a recognizable PDF header is present. It enforces the size limit against incoming bytes even without a Content-Length header. Extra declared size fails early. SQLite stores bytes and metadata in a single transaction with a generated document ID and SHA-256 digest. The API provides a receipt without a download URL. Header validation is a format gate. Enabling PDF processing or downloads requires a separately designed scanning and access-control boundary.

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

Evidence identifies either a document and one-based page number or a source URL, retrieval time, and locator. Both carry an excerpt. Readiness findings require evidence and use `met`, `unmet`, or `unknown`. Later workflows must resolve references against the project, verify source provenance, and enforce approval policy. The schema alone cannot verify those facts.

FastAPI publishes these models at `/openapi.json`, including the future contracts. The checked-in snapshot supports generating the frontend types without a running server. From the repository root:

```sh
uv run --locked python -m backend.export_openapi > docs/openapi.json
npm --prefix frontend run generate:api
```

## MVP limits

- Project records and PDF receipts are the only persisted workflows. Equipment extraction, regulatory lookup, validation, investigation, approval, report generation, and utility submission are future work.
- Run the MVP locally or behind an authenticated private boundary. Application authentication, tenant isolation, abuse controls, retention rules, and malware scanning are prerequisites for handling real customer documents. Use synthetic files for demonstrations.
- Each in-flight upload buffers up to the configured limit. Before external deployment, set request and concurrency limits at the ingress and define a storage quota.
- SQLite startup creates the initial schema and targets one local deployment. Schema migrations, backups, and a scalable storage policy are deployment work. Offset-based paging can shift when new projects are inserted.
