"""Atomic import batches, before-images and guarded rollback."""
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
import json
import sqlite3
from uuid import uuid4

from fastapi import HTTPException

from app.models.standard import StandardMetricStore
from app.models.import_job import ImportJobStore
from app.models.user import UserStore


class BatchStore:
    def __init__(self, path):
        self.path = path
        StandardMetricStore(path)
        ImportJobStore(path)
        UserStore(path)
        with closing(self.connect()) as db, db:
            columns = {r[1] for r in db.execute('PRAGMA table_info(import_jobs)')}
            for name, kind in {
                'import_batch_id': 'TEXT', 'user_id': 'INTEGER',
                'error_count': 'INTEGER NOT NULL DEFAULT 0',
                'status': "TEXT NOT NULL DEFAULT 'legacy'",
            }.items():
                if name not in columns:
                    db.execute(f'ALTER TABLE import_jobs ADD COLUMN {name} {kind}')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS import_batch_unique ON import_jobs(import_batch_id)')
            db.execute("""CREATE TABLE IF NOT EXISTS import_batch_items(
                batch_id TEXT NOT NULL, platform TEXT NOT NULL, video_key TEXT NOT NULL,
                before_json TEXT NOT NULL, after_json TEXT NOT NULL,
                PRIMARY KEY(batch_id, platform, video_key))""")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def insert_row(db, row):
        columns = list(row)
        db.execute(f"INSERT INTO standard_video_metrics ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
                   tuple(row[c] for c in columns))

    @staticmethod
    def audit(db, user, action, target, result, ip):
        db.execute('INSERT INTO audit_logs(user_id,action,target,result,ip,created_at) VALUES (?,?,?,?,?,?)',
                   (user.id, action, target, result, ip, datetime.now(timezone.utc).isoformat()))

    def commit(self, platform, filename, metrics, validation, warnings, user, ip):
        batch_id = uuid4().hex
        # Same-key rows in one file resolve to the last row, as in the original upsert.
        rows = {}
        for metric in metrics:
            row = {k: v.isoformat() if isinstance(v, datetime) else v for k, v in asdict(metric).items()}
            row['import_batch_id'] = batch_id
            rows[metric.video_id_or_title] = row
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for key, row in rows.items():
                before = [dict(r) for r in db.execute(
                    'SELECT * FROM standard_video_metrics WHERE platform=? AND video_id_or_title=?', (platform, key))]
                db.execute('DELETE FROM standard_video_metrics WHERE platform=? AND video_id_or_title=?', (platform, key))
                self.insert_row(db, row)
                db.execute('INSERT INTO import_batch_items VALUES (?,?,?,?,?)',
                           (batch_id, platform, key, json.dumps(before), json.dumps(row)))
            skipped = validation['total'] - validation['valid']
            errors = len({e['row'] for e in validation['errors'] if e['row'] > 1})
            db.execute("""INSERT INTO import_jobs(platform,file_name,imported_count,skipped_count,warnings,created_at,
                       import_batch_id,user_id,error_count,status) VALUES (?,?,?,?,?,?,?,?,?,'committed')""",
                       (platform, filename, len(metrics), skipped, json.dumps(warnings, ensure_ascii=False),
                        datetime.now(timezone.utc).isoformat(), batch_id, user.id, errors))
            self.audit(db, user, 'import_csv', batch_id, f'success: imported={len(metrics)}, skipped={skipped}', ip)
        return batch_id

    def history(self, user):
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT j.*, u.username AS imported_by FROM import_jobs j
                               LEFT JOIN users u ON u.id=j.user_id ORDER BY j.id DESC""").fetchall()
        return [{**dict(r), 'warnings': json.loads(r['warnings']),
                 'can_rollback': r['status'] == 'committed' and
                 (user.role == 'admin' or r['user_id'] == user.id)} for r in rows]

    def rollback(self, batch_id, user, ip):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            job = db.execute('SELECT * FROM import_jobs WHERE import_batch_id=?', (batch_id,)).fetchone()
            if job is None:
                raise HTTPException(404, '导入批次不存在')
            if user.role != 'admin' and job['user_id'] != user.id:
                raise HTTPException(403, '只能撤销本人导入的批次')
            if job['status'] != 'committed':
                raise HTTPException(409, '批次已撤销或不支持撤销')
            items = db.execute('SELECT * FROM import_batch_items WHERE batch_id=?', (batch_id,)).fetchall()
            for item in items:
                current = [dict(r) for r in db.execute(
                    'SELECT * FROM standard_video_metrics WHERE platform=? AND video_id_or_title=?',
                    (item['platform'], item['video_key']))]
                if current != [json.loads(item['after_json'])]:
                    raise HTTPException(409, '该批次记录已被后续批次覆盖或修改，不能撤销')
            for item in items:
                db.execute('DELETE FROM standard_video_metrics WHERE platform=? AND video_id_or_title=? AND import_batch_id=?',
                           (item['platform'], item['video_key'], batch_id))
                for row in json.loads(item['before_json']):
                    self.insert_row(db, row)
            db.execute("UPDATE import_jobs SET status='rolled_back' WHERE import_batch_id=?", (batch_id,))
            self.audit(db, user, 'import_rollback', batch_id, 'success', ip)
        return {'import_batch_id': batch_id, 'status': 'rolled_back', 'reverted': len(items)}

