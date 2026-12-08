from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection, Row, connect
from typing import Iterator
from uuid import UUID, uuid4

from .contracts import ProjectCreate, ProjectPage, SolarProject, UploadedDocument


class Storage:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        connection = connect(self.path)
        try:
            connection.row_factory = Row
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # SQLite inherits the database file permissions for its journal.
        self.path.touch(mode=0o600, exist_ok=True)
        with self.connection() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    jurisdiction TEXT NOT NULL,
                    utility_name TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS projects_created ON projects(created_at, id);

                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id),
                    media_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
                    sha256 TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status = 'quarantined'),
                    uploaded_at TEXT NOT NULL,
                    payload BLOB NOT NULL
                );
                """)

    def ping(self) -> None:
        with self.connection() as connection:
            connection.execute("SELECT id FROM projects LIMIT 1").fetchone()

    def create_project(self, data: ProjectCreate) -> SolarProject:
        project = SolarProject(id=uuid4(), created_at=datetime.now(UTC), **data.model_dump())
        with self.connection() as connection:
            connection.execute(
                """INSERT INTO projects (id, name, jurisdiction, utility_name, created_at)
                   VALUES (:id, :name, :jurisdiction, :utility_name, :created_at)""",
                project.model_dump(mode="json"),
            )
        return project

    def list_projects(self, limit: int, offset: int) -> ProjectPage:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM projects ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                (limit + 1, offset),
            ).fetchall()
        return ProjectPage(
            items=[SolarProject.model_validate(dict(row)) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    def has_project(self, project_id: UUID) -> bool:
        with self.connection() as connection:
            return connection.execute(
                "SELECT 1 FROM projects WHERE id = ?", (str(project_id),)
            ).fetchone() is not None

    def store_document(self, document: UploadedDocument, payload: bytearray) -> None:
        with self.connection() as connection:
            connection.execute(
                """INSERT INTO documents
                       (id, project_id, media_type, size_bytes, sha256, status, uploaded_at, payload)
                   VALUES
                       (:id, :project_id, :media_type, :size_bytes, :sha256, :status,
                        :uploaded_at, :payload)""",
                {**document.model_dump(mode="json"), "payload": payload},
            )
