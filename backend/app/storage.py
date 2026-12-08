from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection, Row, connect
from uuid import UUID, uuid4

from .contracts import (
    PacketReview,
    ProjectCreate,
    ProjectPage,
    ReviewDecision,
    ReviewDecisionInput,
    SolarProject,
    UploadedDocument,
)


class QuotaExceeded(Exception):
    pass


class ReviewAlreadyDecided(Exception):
    pass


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
                CREATE INDEX IF NOT EXISTS documents_project_digest ON documents(project_id, sha256);
                CREATE TABLE IF NOT EXISTS packet_reviews (
                    id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL REFERENCES documents(id),
                    reviewed_at TEXT NOT NULL,
                    snapshot TEXT NOT NULL,
                    UNIQUE (document_id)
                );
                CREATE TABLE IF NOT EXISTS review_decisions (
                    review_id TEXT PRIMARY KEY REFERENCES packet_reviews(id),
                    decision TEXT NOT NULL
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

    def get_project(self, project_id: UUID) -> SolarProject | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (str(project_id),)
            ).fetchone()
        return SolarProject.model_validate(dict(row)) if row else None

    def has_project(self, project_id: UUID) -> bool:
        with self.connection() as connection:
            return connection.execute(
                "SELECT 1 FROM projects WHERE id = ?", (str(project_id),)
            ).fetchone() is not None

    def store_document(
        self, document: UploadedDocument, payload: bytearray, quota_bytes: int,
    ) -> UploadedDocument:
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """SELECT id, project_id, media_type, size_bytes, sha256, status, uploaded_at
                   FROM documents WHERE project_id = ? AND sha256 = ?
                   ORDER BY uploaded_at, id LIMIT 1""",
                (str(document.project_id), document.sha256),
            ).fetchone()
            if existing:
                return UploadedDocument.model_validate(dict(existing))

            used = connection.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM documents").fetchone()[0]
            if used + document.size_bytes > quota_bytes:
                raise QuotaExceeded()

            connection.execute(
                """INSERT INTO documents
                       (id, project_id, media_type, size_bytes, sha256, status, uploaded_at, payload)
                   VALUES
                       (:id, :project_id, :media_type, :size_bytes, :sha256, :status,
                        :uploaded_at, :payload)""",
                {**document.model_dump(mode="json"), "payload": payload},
            )
        return document

    def list_documents(self, project_id: UUID, offset: int) -> list[UploadedDocument]:
        with self.connection() as connection:
            rows = connection.execute(
                """SELECT id, project_id, media_type, size_bytes, sha256, status, uploaded_at
                   FROM documents WHERE project_id = ? ORDER BY uploaded_at DESC, id DESC
                   LIMIT 25 OFFSET ?""",
                (str(project_id), offset),
            ).fetchall()
        return [UploadedDocument.model_validate(dict(row)) for row in rows]

    def document_payload(self, project_id: UUID, document_id: UUID) -> bytes | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload FROM documents WHERE project_id = ? AND id = ?",
                (str(project_id), str(document_id)),
            ).fetchone()
        return row["payload"] if row else None

    def get_review(self, project_id: UUID, document_id: UUID) -> PacketReview | None:
        with self.connection() as connection:
            row = connection.execute(
                """SELECT r.snapshot, s.decision
                   FROM packet_reviews r JOIN documents d ON d.id = r.document_id
                   LEFT JOIN review_decisions s ON s.review_id = r.id
                   WHERE d.project_id = ? AND d.id = ?""",
                (str(project_id), str(document_id)),
            ).fetchone()
        if row is None:
            return None
        review = PacketReview.model_validate_json(row["snapshot"])
        if row["decision"]:
            review.decision = ReviewDecision.model_validate_json(row["decision"])
        return review

    def save_review(self, review: PacketReview) -> None:
        with self.connection() as connection:
            connection.execute(
                """INSERT INTO packet_reviews (id, document_id, reviewed_at, snapshot)
                   VALUES (?, ?, ?, ?) ON CONFLICT(document_id) DO NOTHING""",
                (str(review.id), str(review.document_id), review.reviewed_at.isoformat(),
                 review.model_dump_json()),
            )

    def save_decision(self, review_id: UUID, submission: ReviewDecisionInput) -> None:
        decision = ReviewDecision(
            **submission.model_dump(), decided_at=datetime.now(UTC), reviewer="workspace_operator"
        )
        with self.connection() as connection:
            inserted = connection.execute(
                """INSERT INTO review_decisions (review_id, decision) VALUES (?, ?)
                   ON CONFLICT(review_id) DO NOTHING""",
                (str(review_id), decision.model_dump_json()),
            )
            if not inserted.rowcount:
                existing = connection.execute(
                    "SELECT decision FROM review_decisions WHERE review_id = ?", (str(review_id),)
                ).fetchone()
                prior = ReviewDecision.model_validate_json(existing["decision"])
                if (prior.outcome, prior.note) != (decision.outcome, decision.note):
                    raise ReviewAlreadyDecided()
