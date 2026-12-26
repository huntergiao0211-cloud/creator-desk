"""SQLite persistence for video metadata and immutable metric snapshots."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from pathlib import Path
from typing import Any, Iterable


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


VIDEO_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS videos (
    video_id TEXT PRIMARY KEY,
    open_id TEXT NOT NULL,
    title TEXT,
    cover_image_url TEXT,
    create_time TEXT
);
CREATE TABLE IF NOT EXISTS video_metrics_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL,
    view_count INTEGER,
    like_count INTEGER,
    comment_count INTEGER,
    share_count INTEGER,
    fetched_at TEXT NOT NULL,
    FOREIGN KEY(video_id) REFERENCES videos(video_id)
);
CREATE INDEX IF NOT EXISTS idx_video_snapshots_video_id_id
    ON video_metrics_snapshots(video_id, id DESC);
"""


def _number(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class VideoStore:
    def __init__(self, database_path: str = "tiktok_tokens.db") -> None:
        self.database_path = database_path
        if database_path != ":memory:":
            Path(database_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path, timeout=30, check_same_thread=False
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(VIDEO_TABLE_SQL)

    def save_batch(self, open_id: str, videos: Iterable[dict[str, Any]]) -> int:
        rows = list(videos)
        with self._connect() as connection:
            for video in rows:
                video_id = str(video.get("id") or video.get("video_id") or "")
                if not video_id:
                    continue
                connection.execute(
                    """
                    INSERT INTO videos(video_id, open_id, title, cover_image_url, create_time)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(video_id) DO UPDATE SET
                        open_id = excluded.open_id,
                        title = excluded.title,
                        cover_image_url = excluded.cover_image_url,
                        create_time = excluded.create_time
                    """,
                    (
                        video_id,
                        open_id,
                        video.get("title"),
                        video.get("cover_image_url"),
                        str(video["create_time"])
                        if video.get("create_time") is not None
                        else None,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO video_metrics_snapshots(
                        video_id, view_count, like_count, comment_count,
                        share_count, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        video_id,
                        _number(video.get("view_count")),
                        _number(video.get("like_count")),
                        _number(video.get("comment_count")),
                        _number(video.get("share_count")),
                        _now_iso(),
                    ),
                )
        return sum(1 for video in rows if video.get("id") or video.get("video_id"))

    def list_with_latest(self, open_id: str | None = None) -> list[dict[str, Any]]:
        query = """
            SELECT v.video_id, v.title, v.cover_image_url, v.create_time,
                   s.view_count, s.like_count, s.comment_count, s.share_count,
                   (SELECT MAX(s3.fetched_at) FROM video_metrics_snapshots s3
                    JOIN videos v3 ON v3.video_id = s3.video_id WHERE v3.open_id = v.open_id) AS last_synced_at
            FROM videos v
            LEFT JOIN video_metrics_snapshots s
              ON s.id = (
                  SELECT s2.id FROM video_metrics_snapshots s2
                  WHERE s2.video_id = v.video_id ORDER BY s2.id DESC LIMIT 1
              )
        """
        params: tuple[Any, ...] = ()
        if open_id:
            query += " WHERE v.open_id = ?"
            params = (open_id,)
        query += " ORDER BY v.create_time DESC, v.video_id"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [
            {
                "video_id": row["video_id"],
                "title": row["title"],
                "cover": row["cover_image_url"],
                "create_time": row["create_time"],
                "view_count": row["view_count"],
                "like_count": row["like_count"],
                "comment_count": row["comment_count"],
                "share_count": row["share_count"],
                "last_synced_at": row["last_synced_at"],
            }
            for row in rows
        ]
