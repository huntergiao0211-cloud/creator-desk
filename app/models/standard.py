from __future__ import annotations
from datetime import datetime, timezone
import sqlite3
from contextlib import closing
from pathlib import Path
from app.platforms import StandardVideoMetric

SQL = """
CREATE TABLE IF NOT EXISTS standard_video_metrics(
 platform TEXT NOT NULL, account_name TEXT NOT NULL, video_id_or_title TEXT NOT NULL,
 title TEXT, published_at TEXT, view_count INTEGER, like_count INTEGER,
 comment_count INTEGER, share_count INTEGER, fetched_at TEXT NOT NULL, source_type TEXT NOT NULL,
 UNIQUE(platform, video_id_or_title)
);
"""
class StandardMetricStore:
    def __init__(self, path: str):
        self.path = path
        if path != ':memory:': Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as c, c:
            c.executescript(SQL)
            if 'source_note' not in {r[1] for r in c.execute('PRAGMA table_info(standard_video_metrics)')}:
                c.execute('ALTER TABLE standard_video_metrics ADD COLUMN source_note TEXT')
            if 'import_batch_id' not in {r[1] for r in c.execute('PRAGMA table_info(standard_video_metrics)')}:
                c.execute('ALTER TABLE standard_video_metrics ADD COLUMN import_batch_id TEXT')
    def _connect(self):
        c = sqlite3.connect(self.path, timeout=30); c.row_factory = sqlite3.Row; return c
    def save(self, metrics: list[StandardVideoMetric]) -> int:
        with closing(self._connect()) as c, c:
            for m in metrics:
                iso = lambda v: v.isoformat() if isinstance(v, datetime) else (str(v) if v is not None else None)
                if m.source_type == 'import':
                    # Import keys are title + date; replace only this platform's row.
                    # Works with both legacy triple and current double unique keys.
                    c.execute('DELETE FROM standard_video_metrics WHERE platform=? AND video_id_or_title=?', (m.platform, m.video_id_or_title))
                    c.execute('''INSERT INTO standard_video_metrics
                        (platform,account_name,video_id_or_title,title,published_at,view_count,like_count,comment_count,share_count,fetched_at,source_type,source_note)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''', (m.platform,m.account_name,m.video_id_or_title,m.title,iso(m.published_at),m.view_count,m.like_count,m.comment_count,m.share_count,iso(m.fetched_at),m.source_type,m.source_note))
                    continue
                c.execute("""INSERT OR IGNORE INTO standard_video_metrics
                    (platform,account_name,video_id_or_title,title,published_at,view_count,like_count,comment_count,share_count,fetched_at,source_type)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(platform, video_id_or_title) DO UPDATE SET
                    account_name=excluded.account_name,title=excluded.title,published_at=excluded.published_at,
                    view_count=excluded.view_count,like_count=excluded.like_count,comment_count=excluded.comment_count,
                    share_count=excluded.share_count,fetched_at=excluded.fetched_at,source_type=excluded.source_type""", (m.platform,m.account_name,m.video_id_or_title,m.title,iso(m.published_at),m.view_count,m.like_count,m.comment_count,m.share_count,iso(m.fetched_at),m.source_type))
        return len(metrics)
    def list(self, platform: str | None = None, account_name: str | None = None):
        q = "SELECT * FROM standard_video_metrics WHERE 1=1"; args=[]
        if platform: q += " AND platform=?"; args.append(platform)
        if account_name: q += " AND account_name=?"; args.append(account_name)
        q += " ORDER BY fetched_at DESC"
        with closing(self._connect()) as c: rows=c.execute(q,args).fetchall()
        return [dict(r) for r in rows]
