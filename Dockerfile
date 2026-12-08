FROM node:24-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project \
    && useradd --system --uid 10001 --no-create-home wattready \
    && install -d -m 0700 -o wattready -g wattready /app/data
COPY --chown=10001:10001 backend/ backend/
COPY --from=frontend --chown=10001:10001 /build/dist/ frontend/dist/
ENV WATTREADY_DATABASE_PATH=/app/data/wattready.sqlite3
ENV PYTHONUNBUFFERED=1
USER wattready
EXPOSE 8080
CMD ["./.venv/bin/python", "-m", "backend.serve"]
