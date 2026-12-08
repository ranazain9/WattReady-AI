"""Serve the built frontend and the API on the same origin."""

import os
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

from backend.app.main import create_app


def main() -> None:
    app = create_app()
    frontend = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), access_log=False)


if __name__ == "__main__":
    main()
