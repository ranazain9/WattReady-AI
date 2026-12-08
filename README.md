# WattReady AI

WattReady AI is a workspace for solar interconnection applications. The workspace registers solar projects, quarantines PDFs, and automatically queues a preflight review with page-level evidence, a human decision record, and a downloadable JSON report. Records persist in SQLite.

## Run locally

Use Linux or macOS, Python 3.12, uv, and Node.js 22.12+ (22.x) or 24.x. On Windows use WSL. From the repository root, install the locked dependencies and copy the sample configuration.

```sh
uv sync --locked
npm ci --prefix frontend
cp .env.example .env
python -c 'import secrets; print("WATTREADY_OPERATOR_TOKEN=" + secrets.token_urlsafe(24))' >> .env
```

Start the API in one terminal and the frontend in another.

```sh
uv run --locked uvicorn backend.app.main:app --host 127.0.0.1 --port 8008 --no-access-log
```

```sh
npm --prefix frontend run dev
```

The workspace opens at http://localhost:5173. Sign in with the workspace access token from your local `.env` file. Vite proxies `/api` to port 8008. FastAPI's Swagger UI is at http://127.0.0.1:8008/docs. The health endpoint is `GET /api/v1/health`.

| Setting | Default | Purpose |
| --- | --- | --- |
| `WATTREADY_DATABASE_PATH` | `data/wattready.sqlite3` | SQLite file, resolved relative to the server's working directory |
| `WATTREADY_MAX_UPLOAD_BYTES` | `10485760` | Maximum bytes accepted per PDF, configurable up to 25 MiB |
| `WATTREADY_OPERATOR_TOKEN` | Required for project access | Single-operator bearer token, at least 24 characters |
| `WATTREADY_STORAGE_QUOTA_BYTES` | `262144000` | Maximum total quarantined PDF bytes |
| `WATTREADY_AUTOMATIC_PREFLIGHT` | `true` | Queues new uploads for the background worker. Setting it to false pauses automatic processing |
| `WATTREADY_UPLOAD_TIMEOUT_SECONDS` | `20` | Maximum duration for reading an upload |
| `WATTREADY_LOG_LEVEL` | `INFO` | JSON request log level |
| `WATTREADY_API_PROXY_TARGET` | `http://127.0.0.1:8008` | Vite development backend target, exported in the frontend process environment |

Backend environment variables override `.env`. Set production API routing at the reverse proxy: serve the built `frontend/dist/` and route `/api/` on the same origin to FastAPI.

## Try the synthetic packet

1. Create a project with jurisdiction `New York` and utility `Con Edison`.
2. In Document intake, download the synthetic example PDF and upload it to that project.
3. Open **Packet review** to follow the automatic preflight. You can close the browser and return to that PDF later. The expected DC calculation is 12 × 410 W = 4.92 kW. The fixture declares 5.2 kW, so the DC check fails.
4. Open **PDF evidence** to see the extracted fields. The UL 1741 certificate finding remains unknown and links to the official requirement.
5. Record an operator decision and download the JSON report. An acknowledgment records review of the findings without granting utility approval.

## Background processing

Accepted uploads and their preflight jobs are written together. One worker per app process runs the existing PDF and evidence checks, with up to three automatic attempts for transient errors. Operator decisions still require an explicit action in the workspace. This workflow starts from intake and never retrieves or submits files on its own.

For continuous unattended operation, run the backend on an always-on instance with persistent storage for the SQLite file. Render Free can sleep and reset its local filesystem. Use synthetic files and download reports you want to keep.

## Connect Google Drive

[Set up Google Drive intake](docs/google-drive.md) to send PDFs from a designated folder through automatic preflight. Add an OAuth web client and configure it in your hosting environment before connecting a folder.

## Verify

```sh
uv run --locked pytest
uv run --locked ruff check .
npm --prefix frontend test
npm --prefix frontend run build
```

See [architecture and API contracts](docs/architecture.md) for the module boundaries, upload protocol, contract regeneration, and deployment limits. See [engineering conventions](AGENTS.md) before modifying the foundation.
