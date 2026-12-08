# WattReady AI — Codex instructions

Repository: `ranazain9/WattReady-AI`. Respect actual authorship and preserve legitimate commit attribution; do not add automatic AI co-author footers.

## Goal
Build a narrowly scoped, evidence-backed solar interconnection application preflight assistant. It does not certify electrical safety, issue regulatory decisions or automatically submit applications.

## Development rules
- Read existing code and tests before changes; implement one tested vertical slice per PR.
- Stack: Python/FastAPI/Pydantic/LangGraph/SQLite backend and React/TypeScript/Vite/Tailwind frontend, unless implementation evidence justifies a change.
- Never invent utility regulations or mark incomplete evidence as compliant. All regulatory findings require clause, page/section, jurisdiction, and document version.
- Distinguish extracted facts from validated assertions. Use deterministic code for numerical checks; use models only for interpretation and bounded reasoning.
- Every sensitive mutation requires a human approval step; store a reviewable audit trail.
- Use environment-managed secrets; do not commit `.env`, keys, real customer files or sensitive sample documents.
- Label test fixtures and simulated demos; measure real benchmark outcomes rather than inventing results.
- Keep scope achievable: one supported utility and one application type at first.
- Use tests, linting, and a clear PR summary with limitations; do not merge unreviewed changes.

## Foundation module boundaries and testing
- Keep HTTP transport in `backend/app/main.py`, public Pydantic types in `backend/app/contracts.py`, upload acceptance in `backend/app/uploads.py`, and SQLite access in `backend/app/storage.py`. Keep frontend transport and wire types in `frontend/src/api/`.
- Use Pydantic as the API contract source. Regenerate OpenAPI and TypeScript types together using the architecture guide after contract changes.
- Run `uv run --locked pytest`, `npm --prefix frontend test`, and `npm --prefix frontend run build` before opening a PR. Include test coverage for changed API behavior and security boundaries. Use synthetic fixtures and temporary databases.

## Skills
Use `wattready-agent-engineering` for orchestration and compliance processing, `wattready-product-ux` for interactive interface work, and `wattready-quality-security` for test and security audits. Match the appropriate skill to the task.

## Timing and eligibility
The Agent Stack 48 project build window is reported to begin December 11, 2026 at 21:00 PKT. Project code created before then may be ineligible for submission. Do not misrepresent commit times or work provenance. Follow the organizer's published rules and clarification.
