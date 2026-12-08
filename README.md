# WattReady AI

WattReady AI is a workspace for solar interconnection applications. The foundation lets a user register a project, browse project records, and quarantine a PDF against a project. Project and document data persist in SQLite.

## Run locally

Use Python 3.12, uv, and Node.js 22.12+ (22.x) or 24.x. From the repository root, install the locked dependencies and copy the sample configuration.

```sh
uv sync --locked
npm ci --prefix frontend
cp .env.example .env
```

Start the API in one terminal and the frontend in another.

```sh
uv run --locked uvicorn backend.app.main:app --host 127.0.0.1 --port 8008 --no-access-log
```

```sh
npm --prefix frontend run dev
```

The workspace opens at http://localhost:5173. Vite proxies `/api` to port 8008. FastAPI's Swagger UI is at http://127.0.0.1:8008/docs. The health endpoint is `GET /api/v1/health`.

| Setting | Default | Purpose |
| --- | --- | --- |
| `WATTREADY_DATABASE_PATH` | `data/wattready.sqlite3` | SQLite file, resolved relative to the server's working directory |
| `WATTREADY_MAX_UPLOAD_BYTES` | `10485760` | Maximum bytes accepted per PDF, configurable up to 25 MiB |
| `WATTREADY_LOG_LEVEL` | `INFO` | JSON request log level |
| `WATTREADY_API_PROXY_TARGET` | `http://127.0.0.1:8008` | Vite development backend target, exported in the frontend process environment |

Backend environment variables override `.env`. Set production API routing at the reverse proxy: serve the built `frontend/dist/` and route `/api/` on the same origin to FastAPI.

## Verify

```sh
uv run --locked pytest
npm --prefix frontend test
npm --prefix frontend run build
```

See [architecture and API contracts](docs/architecture.md) for the module boundaries, upload protocol, contract regeneration, and deployment limits. See [engineering conventions](AGENTS.md) before modifying the foundation.
