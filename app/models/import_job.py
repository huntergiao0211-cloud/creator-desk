from __future__ import annotations
from datetime import datetime, timezone
import json, sqlite3
from pathlib import Path

SQL = """CREATE TABLE IF NOT EXISTS import_jobs(
 id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL, file_name TEXT NOT NULL,
 imported_count INTEGER NOT NULL, skipped_count INTEGER NOT NULL, warnings TEXT NOT NULL,
 created_at TEXT NOT NULL
);"""

class ImportJobStore:
    def __init__(self, path: str):
        self.path = path
        if path != ':memory:': Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(path) as db: db.executescript(SQL)
    def add(self, platform, file_name, imported_count, skipped_count, warnings):
        now = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.path) as db:
            db.execute('INSERT INTO import_jobs(platform,file_name,imported_count,skipped_count,warnings,created_at) VALUES (?,?,?,?,?,?)', (platform,file_name,imported_count,skipped_count,json.dumps(warnings,ensure_ascii=False),now))
        return now
    def list(self):
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            rows=db.execute('SELECT id,platform,file_name,imported_count,skipped_count,warnings,created_at FROM import_jobs ORDER BY id DESC').fetchall()
        return [{**dict(r), 'warnings': json.loads(r['warnings'])} for r in rows]
