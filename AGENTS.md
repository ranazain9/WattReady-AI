# Engineering conventions

- Keep HTTP transport in `backend/app/main.py`, public Pydantic types in `backend/app/contracts.py`, upload acceptance in `backend/app/uploads.py`, and SQLite access in `backend/app/storage.py`. Keep frontend transport and wire types in `frontend/src/api/`.
- Use explicit types at API and persistence boundaries. Use parameterized SQL, validated environment settings, and structured logs that exclude payloads, credentials, identifiers, and customer data.
- Treat uploaded bytes as untrusted. Keep them quarantined outside the web root, preserve a per-request byte limit, and keep original filenames out of storage paths. Any future scanning, parsing, or release requires a separately designed processing boundary.
- Use Pydantic as the API contract source. Regenerate OpenAPI and TypeScript types together using the architecture guide after contract changes.
- Keep `uv.lock` and `frontend/package-lock.json` in sync with dependency updates. Store secrets in environment variables or a secrets manager and leave keys out of the repository.
- Run `uv run --locked pytest`, `npm --prefix frontend test`, and `npm --prefix frontend run build` before opening a PR. Include test coverage for changed API behavior and security boundaries. Use synthetic fixtures and temporary databases.
- Keep foundational work focused on project intake, document quarantine, and data contracts. Implementation of research agents, extraction, rule evaluation, approval workflows, reporting, and utility submissions belongs in later changes with their own evidence and tests.
- Cite official material for regulatory assertions. Preserve repository ownership and contributor attribution. Use the configured Git identity and omit automatic attribution trailers.
