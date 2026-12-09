from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from sqlite3 import Row
from time import time
from uuid import UUID, uuid4

from .contracts import GoogleDriveConnect
from .storage import LEGACY_OWNER, Storage
from .uploads import pdf_receipt

STATE_TTL_SECONDS = 600


def state_digest(state: str) -> str:
    return sha256(state.encode()).hexdigest()


@dataclass(frozen=True)
class Connection:
    id: str
    project_id: UUID
    folder_id: str
    folder_name: str
    encrypted_refresh_token: bytes
    page_token: str | None
    status: str
    last_scan_at: str | None


class DriveStore:
    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def initialize(self) -> None:
        with self.storage.connection() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS drive_oauth_pending (
                    digest TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id),
                    folder_id TEXT NOT NULL,
                    encrypted_verifier BLOB NOT NULL,
                    expires_at REAL NOT NULL,
                    claimed INTEGER NOT NULL DEFAULT 0,
                    owner TEXT NOT NULL DEFAULT 'operator'
                );
                CREATE TABLE IF NOT EXISTS drive_connections (
                    owner TEXT PRIMARY KEY,
                    id TEXT NOT NULL UNIQUE,
                    project_id TEXT NOT NULL REFERENCES projects(id),
                    folder_id TEXT NOT NULL,
                    folder_name TEXT NOT NULL,
                    encrypted_refresh_token BLOB NOT NULL,
                    page_token TEXT,
                    status TEXT NOT NULL DEFAULT 'connected',
                    last_scan_at TEXT
                );
                CREATE TABLE IF NOT EXISTS drive_imports (
                    project_id TEXT NOT NULL REFERENCES projects(id),
                    file_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    document_id TEXT NOT NULL REFERENCES documents(id),
                    PRIMARY KEY (project_id, file_id, version)
                );
                """)

        with self.storage.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(drive_oauth_pending)")}
            if "owner" not in columns:
                connection.execute(
                    "ALTER TABLE drive_oauth_pending ADD COLUMN owner TEXT NOT NULL DEFAULT 'operator'"
                )
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'drive_source'"
            ).fetchone():
                connection.execute("""
                    INSERT OR IGNORE INTO drive_connections (
                        owner, id, project_id, folder_id, folder_name, encrypted_refresh_token,
                        page_token, status, last_scan_at
                    )
                    SELECT 'operator', id, project_id, folder_id, folder_name, encrypted_refresh_token,
                           page_token, status, last_scan_at FROM drive_source
                """)
                connection.execute("DROP TABLE drive_source")

    def begin(self, state: str, request: GoogleDriveConnect, verifier: bytes, owner: str) -> None:
        with self.storage.connection() as connection:
            connection.execute(
                "DELETE FROM drive_oauth_pending WHERE owner = ? OR expires_at <= ?", (owner, time())
            )
            connection.execute(
                """INSERT INTO drive_oauth_pending
                   (digest, project_id, folder_id, encrypted_verifier, expires_at, owner)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (state_digest(state), str(request.project_id), request.folder_id,
                 verifier, time() + STATE_TTL_SECONDS, owner),
            )

    def claim(self, state: str) -> tuple[UUID, str, bytes, str] | None:
        with self.storage.connection() as connection, closing(connection.execute(
            """UPDATE drive_oauth_pending SET claimed = 1
               WHERE digest = ? AND expires_at > ? AND claimed = 0
               RETURNING project_id, folder_id, encrypted_verifier, owner""",
            (state_digest(state), time()),
        )) as cursor:
            row = cursor.fetchone()
        return (UUID(row["project_id"]), row["folder_id"], row["encrypted_verifier"], row["owner"]) if row else None

    def finish(self, state: str, folder_name: str, encrypted_refresh_token: bytes) -> bool:
        with self.storage.connection() as connection, closing(connection.execute(
            """DELETE FROM drive_oauth_pending
               WHERE digest = ? AND expires_at > ? AND claimed = 1 RETURNING project_id, folder_id, owner""",
            (state_digest(state), time()),
        )) as cursor:
            row = cursor.fetchone()
            if row is None:
                return False
            connection.execute(
                """INSERT OR REPLACE INTO drive_connections
                   (owner, id, project_id, folder_id, folder_name, encrypted_refresh_token)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (row["owner"], str(uuid4()), row["project_id"], row["folder_id"], folder_name,
                 encrypted_refresh_token),
            )
        return True

    def disconnect(self, owner: str = LEGACY_OWNER) -> None:
        with self.storage.connection() as connection:
            connection.execute("DELETE FROM drive_oauth_pending WHERE owner = ?", (owner,))
            connection.execute("DELETE FROM drive_connections WHERE owner = ?", (owner,))

    def current(self, owner: str = LEGACY_OWNER) -> Connection | None:
        with self.storage.connection() as connection:
            row = connection.execute("SELECT * FROM drive_connections WHERE owner = ?", (owner,)).fetchone()
        return self._from_row(row) if row else None

    def due_connections(self) -> list[Connection]:
        with self.storage.connection() as connection:
            rows = connection.execute(
                """SELECT * FROM drive_connections WHERE status != 'reauthorize'
                   ORDER BY last_scan_at, owner LIMIT 10"""
            ).fetchall()
        return [self._from_row(row) for row in rows]

    @staticmethod
    def _from_row(row: Row) -> Connection:
        return Connection(
            id=row["id"], project_id=UUID(row["project_id"]), folder_id=row["folder_id"],
            folder_name=row["folder_name"], page_token=row["page_token"],
            encrypted_refresh_token=row["encrypted_refresh_token"],
            status=row["status"], last_scan_at=row["last_scan_at"],
        )

    def imported(self, source: Connection, file_id: str, version: str) -> bool:
        with self.storage.connection() as connection:
            return connection.execute(
                "SELECT 1 FROM drive_imports WHERE project_id = ? AND file_id = ? AND version = ?",
                (str(source.project_id), file_id, version),
            ).fetchone() is not None

    def save_pdf(
        self, source: Connection, file_id: str, version: str, body: bytearray, quota_bytes: int,
    ) -> bool:
        with self.storage.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM drive_connections WHERE id = ?", (source.id,)).fetchone() is None:
                return False
            receipt = self.storage.store_document(
                pdf_receipt(source.project_id, body), body, quota_bytes,
                automatic_preflight=True, transaction=connection,
            )
            connection.execute(
                """INSERT INTO drive_imports (project_id, file_id, version, document_id)
                   VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                (str(source.project_id), file_id, version, str(receipt.id)),
            )
        return True

    def record_scan(self, source_id: str, status: str, next_page: str | None) -> None:
        with self.storage.connection() as connection:
            connection.execute(
                """UPDATE drive_connections SET status = ?, page_token = ?, last_scan_at = ?
                   WHERE id = ?""",
                (status, next_page, datetime.now(UTC).isoformat(), source_id),
            )
