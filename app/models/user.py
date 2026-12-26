"""Minimal users and append-only audit log persistence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3
from pathlib import Path
from typing import Any

import bcrypt


ROLES = {"admin", "operator", "viewer"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class User:
    id: int
    username: str
    role: str
    is_active: bool
    created_at: str


class UserStore:
    """SQLite repository for users and append-only audit events."""

    def __init__(self, path: str = "tiktok_tokens.db") -> None:
        self.path = path
        if path != ":memory:":
            Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        db.row_factory = sqlite3.Row
        return db

    def initialize(self) -> None:
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('admin', 'operator', 'viewer')),
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    action TEXT NOT NULL,
                    target TEXT NOT NULL,
                    result TEXT NOT NULL,
                    ip TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _row(row: sqlite3.Row | None) -> User | None:
        if row is None:
            return None
        return User(
            id=int(row["id"]),
            username=row["username"],
            role=row["role"],
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
        )

    def get(self, user_id: int) -> User | None:
        with self._connect() as db:
            row = db.execute("SELECT id, username, role, is_active, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
        return self._row(row)

    def by_username(self, username: str) -> User | None:
        with self._connect() as db:
            row = db.execute("SELECT id, username, role, is_active, created_at FROM users WHERE username = ?", (username,)).fetchone()
        return self._row(row)

    def count(self) -> int:
        with self._connect() as db:
            return int(db.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def admin_count(self) -> int:
        with self._connect() as db:
            return int(db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1").fetchone()[0])

    def list(self) -> list[User]:
        with self._connect() as db:
            rows = db.execute("SELECT id, username, role, is_active, created_at FROM users ORDER BY id").fetchall()
        return [self._row(row) for row in rows if row is not None]

    def create(self, username: str, password: str, role: str = "viewer") -> User:
        if role not in ROLES:
            raise ValueError("invalid role")
        if not username.strip() or not password:
            raise ValueError("username and password are required")
        if role == "admin" and self.admin_count() >= 1:
            raise ValueError("only one active admin is allowed")
        now = utc_now()
        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO users(username, password_hash, role, is_active, created_at) VALUES (?, ?, ?, 1, ?)",
                (username.strip(), password_hash, role, now),
            )
            user_id = int(cursor.lastrowid)
        return self.get(user_id)  # type: ignore[return-value]

    def verify(self, username: str, password: str) -> User | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if row is None or not bool(row["is_active"]):
            return None
        try:
            valid = bcrypt.checkpw(password.encode("utf-8"), row["password_hash"].encode("ascii"))
        except (ValueError, TypeError):
            valid = False
        if not valid:
            return None
        return self._row(row)

    def update(self, user_id: int, *, role: str | None = None, is_active: bool | None = None) -> User | None:
        current = self.get(user_id)
        if current is None:
            return None
        new_role = role or current.role
        if new_role not in ROLES:
            raise ValueError("invalid role")
        new_active = current.is_active if is_active is None else bool(is_active)
        if new_role == "admin" and new_active and (current.role != "admin" or not current.is_active) and self.admin_count() >= 1:
            raise ValueError("only one active admin is allowed")
        with self._connect() as db:
            db.execute("UPDATE users SET role = ?, is_active = ? WHERE id = ?", (new_role, int(new_active), user_id))
        return self.get(user_id)

    def audit(self, user_id: int | None, action: str, target: str, result: str, ip: str | None) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO audit_logs(user_id, action, target, result, ip, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, action, target[:200], result[:500], ip, utc_now()),
            )

    def audit_list(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                """
                SELECT a.id, a.user_id, u.username, a.action, a.target, a.result, a.ip, a.created_at
                FROM audit_logs a LEFT JOIN users u ON u.id = a.user_id
                ORDER BY a.id DESC LIMIT ?
                """,
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [dict(row) for row in rows]


__all__ = ["ROLES", "User", "UserStore"]
