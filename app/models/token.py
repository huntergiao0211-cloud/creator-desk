"""SQLite persistence for TikTok OAuth tokens."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import sqlite3
import os
from cryptography.fernet import Fernet, MultiFernet
from pathlib import Path
from typing import Optional
from contextlib import contextmanager


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def as_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


# Names used by the service layer. Keeping serialization in one place avoids
# accidentally storing a local-time timestamp in SQLite.
datetime_to_db = as_iso


TOKEN_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS tiktok_token (
    open_id TEXT PRIMARY KEY,
    access_token TEXT NOT NULL,
    refresh_token TEXT NOT NULL,
    access_token_expires_at TEXT NOT NULL,
    refresh_token_expires_at TEXT NOT NULL,
    scope TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    refresh_in_progress INTEGER NOT NULL DEFAULT 0,
    refresh_started_at TEXT
)
"""


def parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


@dataclass
class TikTokToken:
    open_id: str
    access_token: str
    refresh_token: str
    access_token_expires_at: datetime
    refresh_token_expires_at: datetime
    scope: str
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    refresh_in_progress: bool = False

    @classmethod
    def from_row(cls, row: dict) -> "TikTokToken":
        return cls(
            open_id=row["open_id"],
            access_token=row["access_token"],
            refresh_token=row["refresh_token"],
            access_token_expires_at=parse_datetime(row["access_token_expires_at"]),
            refresh_token_expires_at=parse_datetime(row["refresh_token_expires_at"]),
            scope=row["scope"],
            created_at=parse_datetime(row["created_at"]),
            updated_at=parse_datetime(row["updated_at"]),
            refresh_in_progress=bool(row.get("refresh_in_progress", 0)),
        )

    def db_values(self) -> tuple:
        return (
            self.open_id,
            self.access_token,
            self.refresh_token,
            datetime_to_db(self.access_token_expires_at),
            datetime_to_db(self.refresh_token_expires_at),
            self.scope,
            datetime_to_db(self.created_at),
            datetime_to_db(self.updated_at),
            int(self.refresh_in_progress),
        )


class TokenStore:
    """Small SQLite repository. Each operation uses a short-lived connection."""

    def __init__(self, database_path: str = "tiktok_tokens.db") -> None:
        self.database_path = database_path
        if database_path != ":memory:":
            Path(database_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @staticmethod
    def _cipher() -> Fernet | MultiFernet:
        key = os.getenv("TIKTOK_TOKEN_ENCRYPTION_KEY")
        next_key = os.getenv("TIKTOK_TOKEN_ENCRYPTION_NEXT_KEY")
        if not key:
            try:
                from app.config import get_settings
                settings = get_settings()
                key = settings.token_encryption_key
                next_key = next_key or settings.token_encryption_next_key
            except Exception:
                pass
        if not key:
            raise RuntimeError("TIKTOK_TOKEN_ENCRYPTION_KEY is required")
        if next_key and next_key != key:
            return MultiFernet([Fernet(next_key.encode()), Fernet(key.encode())])
        return Fernet(key.encode())

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path,
            timeout=30,
            isolation_level=None,
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tiktok_token (
                    open_id TEXT PRIMARY KEY,
                    access_token TEXT NOT NULL,
                    refresh_token TEXT NOT NULL,
                    access_token_expires_at TEXT NOT NULL,
                    refresh_token_expires_at TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    refresh_in_progress INTEGER NOT NULL DEFAULT 0,
                    refresh_started_at TEXT
                )
                """
            )

        # Projects created before the marker was introduced can still be opened.
        with self._connection() as connection:
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(tiktok_token)")
            }
            if "refresh_in_progress" not in columns:
                connection.execute(
                    "ALTER TABLE tiktok_token ADD COLUMN refresh_in_progress INTEGER NOT NULL DEFAULT 0"
                )
            if "refresh_started_at" not in columns:
                connection.execute("ALTER TABLE tiktok_token ADD COLUMN refresh_started_at TEXT")
            connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_tiktok_token_open_id ON tiktok_token(open_id)")

    def _row_to_token(self, row: sqlite3.Row | None) -> Optional[TikTokToken]:
        if row is None:
            return None
        cipher = self._cipher()
        return TikTokToken(
            open_id=row["open_id"],
            access_token=cipher.decrypt(row["access_token"].encode()).decode(),
            refresh_token=cipher.decrypt(row["refresh_token"].encode()).decode(),
            access_token_expires_at=parse_datetime(row["access_token_expires_at"]),
            refresh_token_expires_at=parse_datetime(row["refresh_token_expires_at"]),
            scope=row["scope"],
            created_at=parse_datetime(row["created_at"]),
            updated_at=parse_datetime(row["updated_at"]),
            refresh_in_progress=bool(row["refresh_in_progress"]),
        )

    def get(self, open_id: str) -> Optional[TikTokToken]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM tiktok_token WHERE open_id = ?", (open_id,)
            ).fetchone()
        return self._row_to_token(row)

    def upsert(self, token: TikTokToken) -> None:
        cipher = self._cipher()
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO tiktok_token (
                    open_id, access_token, refresh_token,
                    access_token_expires_at, refresh_token_expires_at,
                    scope, created_at, updated_at, refresh_in_progress, refresh_started_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(open_id) DO UPDATE SET
                    access_token = excluded.access_token,
                    refresh_token = excluded.refresh_token,
                    access_token_expires_at = excluded.access_token_expires_at,
                    refresh_token_expires_at = excluded.refresh_token_expires_at,
                    scope = excluded.scope,
                    updated_at = excluded.updated_at,
                    refresh_in_progress = excluded.refresh_in_progress
                    ,refresh_started_at = excluded.refresh_started_at
                """,
                (
                    token.open_id,
                    cipher.encrypt(token.access_token.encode()).decode(),
                    cipher.encrypt(token.refresh_token.encode()).decode(),
                    as_iso(token.access_token_expires_at),
                    as_iso(token.refresh_token_expires_at),
                    token.scope,
                    as_iso(token.created_at),
                    as_iso(token.updated_at),
                    int(token.refresh_in_progress),
                    None,
                ),
            )

    def save_from_oauth(
        self,
        *,
        open_id: str,
        access_token: str,
        refresh_token: str,
        access_token_expires_at: datetime,
        refresh_token_expires_at: datetime,
        scope: str,
    ) -> TikTokToken:
        now = utc_now()
        token = TikTokToken(
            open_id=open_id,
            access_token=access_token,
            refresh_token=refresh_token,
            access_token_expires_at=access_token_expires_at,
            refresh_token_expires_at=refresh_token_expires_at,
            scope=scope,
            created_at=now,
            updated_at=now,
        )
        existing = self.get(open_id)
        if existing:
            token.created_at = existing.created_at
        self.upsert(token)
        return token

    def claim_refresh(self, open_id: str) -> bool:
        """Atomically claim the refresh marker for one token row."""
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE tiktok_token SET refresh_in_progress = 1, refresh_started_at = ?
                WHERE open_id = ? AND refresh_in_progress = 0
                """,
                (as_iso(utc_now()), open_id),
            )
            connection.commit()
        return cursor.rowcount == 1

    def clear_refresh_marker(self, open_id: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE tiktok_token SET refresh_in_progress = 0, refresh_started_at = NULL WHERE open_id = ?",
                (open_id,),
            )

    def complete_refresh(self, token: TikTokToken) -> TikTokToken:
        """Atomically rotate both encrypted tokens and expiry values."""
        cipher = self._cipher()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """UPDATE tiktok_token SET access_token=?, refresh_token=?,
                   access_token_expires_at=?, refresh_token_expires_at=?, scope=?,
                   updated_at=?, refresh_in_progress=0, refresh_started_at=NULL
                   WHERE open_id=?""",
                (cipher.encrypt(token.access_token.encode()).decode(), cipher.encrypt(token.refresh_token.encode()).decode(),
                 as_iso(token.access_token_expires_at), as_iso(token.refresh_token_expires_at), token.scope,
                 as_iso(token.updated_at), token.open_id),
            )
            connection.commit()
        return self.get(token.open_id)

    def rotate_one(self, open_id: str, new_key: str) -> bool:
        """Re-encrypt one account without exposing token material."""
        old_cipher = self._cipher()
        new_cipher = Fernet(new_key.encode())
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT access_token, refresh_token FROM tiktok_token WHERE open_id = ?",
                (open_id,),
            ).fetchone()
            if row is None:
                connection.rollback()
                return False
            access_token = old_cipher.decrypt(row["access_token"].encode()).decode()
            refresh_token = old_cipher.decrypt(row["refresh_token"].encode()).decode()
            connection.execute(
                "UPDATE tiktok_token SET access_token = ?, refresh_token = ?, updated_at = ? WHERE open_id = ?",
                (new_cipher.encrypt(access_token.encode()).decode(), new_cipher.encrypt(refresh_token.encode()).decode(), as_iso(utc_now()), open_id),
            )
            connection.commit()
        return True

