from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection, Row, connect
from time import time
from uuid import UUID, uuid4

from .contracts import (
    PacketReview,
    PreflightStatus,
    ProjectCreate,
    ProjectPage,
    ReviewDecision,
    ReviewDecisionInput,
    SolarProject,
    UploadedDocument,
)


class QuotaExceeded(Exception):
    pass


class PreflightQueueFull(Exception):
    pass


class ReviewAlreadyDecided(Exception):
    pass


LEGACY_OWNER = "operator"
MAX_PREFLIGHT_ATTEMPTS = 3
MAX_PENDING_PREFLIGHTS = 100
# The PDF subprocess has an eight-second time limit.
PREFLIGHT_LEASE_SECONDS = 45


@dataclass(frozen=True)
class PreflightClaim:
    project_id: UUID
    document_id: UUID
    lease_key: str
    attempts: int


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
                CREATE TABLE IF NOT EXISTS preflight_jobs (
                    document_id TEXT PRIMARY KEY REFERENCES documents(id),
                    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'complete', 'failed')),
                    attempts INTEGER NOT NULL DEFAULT 0,
                    available_at REAL NOT NULL,
                    lease_until REAL,
                    lease_key TEXT
                );
                CREATE INDEX IF NOT EXISTS preflight_pending ON preflight_jobs(status, available_at);
                """)

        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(projects)")}
            if "owner" not in columns:
                connection.execute("ALTER TABLE projects ADD COLUMN owner TEXT NOT NULL DEFAULT 'operator'")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS projects_by_owner ON projects(owner, created_at, id)"
            )

    def ping(self) -> None:
        with self.connection() as connection:
            connection.execute("SELECT id FROM projects LIMIT 1").fetchone()

    def create_project(self, data: ProjectCreate, *, owner: str = LEGACY_OWNER) -> SolarProject:
        project = SolarProject(id=uuid4(), created_at=datetime.now(UTC), **data.model_dump())
        with self.connection() as connection:
            connection.execute(
                """INSERT INTO projects (id, name, jurisdiction, utility_name, created_at, owner)
                   VALUES (:id, :name, :jurisdiction, :utility_name, :created_at, :owner)""",
                {**project.model_dump(mode="json"), "owner": owner},
            )
        return project

    def list_projects(self, limit: int, offset: int, *, owner: str = LEGACY_OWNER) -> ProjectPage:
        with self.connection() as connection:
            rows = connection.execute(
                """SELECT id, name, jurisdiction, utility_name, created_at FROM projects
                   WHERE owner = ? ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?""",
                (owner, limit + 1, offset),
            ).fetchall()
        return ProjectPage(
            items=[SolarProject.model_validate(dict(row)) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    def get_project(self, project_id: UUID) -> SolarProject | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT id, name, jurisdiction, utility_name, created_at FROM projects WHERE id = ?",
                (str(project_id),)
            ).fetchone()
        return SolarProject.model_validate(dict(row)) if row else None

    def has_project(self, project_id: UUID, *, owner: str | None = None) -> bool:
        with self.connection() as connection:
            return connection.execute(
                "SELECT 1 FROM projects WHERE id = ? AND (? IS NULL OR owner = ?)",
                (str(project_id), owner, owner)
            ).fetchone() is not None

    def store_document(
        self, document: UploadedDocument, payload: bytearray, quota_bytes: int,
        *, automatic_preflight: bool = False, transaction: Connection | None = None,
    ) -> UploadedDocument:
        with (self.connection() if transaction is None else nullcontext(transaction)) as connection:
            if transaction is None:
                connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """SELECT id, project_id, media_type, size_bytes, sha256, status, uploaded_at
                   FROM documents WHERE project_id = ? AND sha256 = ?
                   ORDER BY uploaded_at, id LIMIT 1""",
                (str(document.project_id), document.sha256),
            ).fetchone()
            if existing:
                receipt = UploadedDocument.model_validate(dict(existing))
                if automatic_preflight:
                    self._enqueue_preflight(connection, receipt.id)
                return receipt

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
            if automatic_preflight:
                self._enqueue_preflight(connection, document.id)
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

    def _enqueue_preflight(self, connection: Connection, document_id: UUID) -> None:
        document = str(document_id)
        if connection.execute(
            """SELECT 1 FROM preflight_jobs WHERE document_id = ?
               UNION ALL SELECT 1 FROM packet_reviews WHERE document_id = ?""",
            (document, document),
        ).fetchone():
            return
        pending = connection.execute(
            "SELECT count(*) FROM preflight_jobs WHERE status IN ('queued', 'running')"
        ).fetchone()[0]
        if pending >= MAX_PENDING_PREFLIGHTS:
            raise PreflightQueueFull()
        connection.execute(
            "INSERT INTO preflight_jobs (document_id, status, available_at) VALUES (?, 'queued', ?)",
            (document, time()),
        )

    def preflight_status(self, project_id: UUID, document_id: UUID) -> PreflightStatus | None:
        with self.connection() as connection:
            row = connection.execute(
                """SELECT CASE WHEN r.id IS NOT NULL THEN 'complete'
                               ELSE COALESCE(j.status, 'not_queued') END AS status,
                          COALESCE(j.attempts, 0) AS attempts
                   FROM documents d
                   LEFT JOIN preflight_jobs j ON j.document_id = d.id
                   LEFT JOIN packet_reviews r ON r.document_id = d.id
                   WHERE d.project_id = ? AND d.id = ?""",
                (str(project_id), str(document_id)),
            ).fetchone()
        return PreflightStatus.model_validate(dict(row)) if row else None

    def claim_preflight(self) -> PreflightClaim | None:
        now = time()
        key = str(uuid4())
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """UPDATE preflight_jobs SET status = 'failed', lease_until = NULL, lease_key = NULL
                   WHERE status = 'running' AND lease_until <= ? AND attempts >= ?""",
                (now, MAX_PREFLIGHT_ATTEMPTS),
            )
            row = connection.execute(
                """SELECT j.document_id, j.attempts, d.project_id
                   FROM preflight_jobs j JOIN documents d ON d.id = j.document_id
                   WHERE (j.status = 'queued' AND j.available_at <= ?)
                      OR (j.status = 'running' AND j.lease_until <= ?)
                   ORDER BY j.available_at, j.document_id LIMIT 1""",
                (now, now),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                """UPDATE preflight_jobs SET status = 'running', attempts = attempts + 1,
                   lease_until = ?, lease_key = ? WHERE document_id = ?""",
                (now + PREFLIGHT_LEASE_SECONDS, key, row["document_id"]),
            )
        return PreflightClaim(
            UUID(row["project_id"]), UUID(row["document_id"]), key, row["attempts"] + 1
        )

    def fail_preflight(self, claim: PreflightClaim) -> None:
        status = "failed" if claim.attempts >= MAX_PREFLIGHT_ATTEMPTS else "queued"
        with self.connection() as connection:
            connection.execute(
                """UPDATE preflight_jobs SET status = ?, available_at = ?,
                   lease_until = NULL, lease_key = NULL
                   WHERE document_id = ? AND lease_key = ?""",
                (status, time() + 5 * claim.attempts, str(claim.document_id), claim.lease_key),
            )

    def save_review(self, review: PacketReview, *, claim: PreflightClaim | None = None) -> None:
        document_id = str(review.document_id)
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if claim is not None:
                owns_job = connection.execute(
                    "SELECT 1 FROM preflight_jobs WHERE document_id = ? AND lease_key = ?",
                    (document_id, claim.lease_key),
                ).fetchone()
                if not owns_job:
                    return
            connection.execute(
                """INSERT INTO packet_reviews (id, document_id, reviewed_at, snapshot)
                   VALUES (?, ?, ?, ?) ON CONFLICT(document_id) DO NOTHING""",
                (str(review.id), document_id, review.reviewed_at.isoformat(), review.model_dump_json()),
            )
            connection.execute(
                """UPDATE preflight_jobs SET status = 'complete', lease_until = NULL, lease_key = NULL
                   WHERE document_id = ?""",
                (document_id,),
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
