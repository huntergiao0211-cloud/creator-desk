import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.models.import_batch import BatchStore
from app.models.token import TokenStore
from app.models.user import UserStore
from app.models.video import VideoStore
from app.operations import health_payload, operational_counts, probe_database
from scripts.backup_db import backup_database
from scripts import health_check
from scripts.rotate_key import rotate_account
from cryptography.fernet import Fernet


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "data.db"
    monkeypatch.setenv("TIKTOK_DB_PATH", str(path))
    monkeypatch.setenv("DATABASE_PATH", str(path))
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "test-key")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", secrets.token_urlsafe(20))
    monkeypatch.setenv("TIKTOK_REDIRECT_URI", "http://localhost/callback")
    monkeypatch.setenv("TIKTOK_SANDBOX", "true")
    get_settings.cache_clear()
    TokenStore(str(path))
    VideoStore(str(path))
    BatchStore(str(path))
    yield path
    get_settings.cache_clear()


def add_expired_token(db):
    now = datetime.now(timezone.utc)
    cipher = Fernet(os.environ["TIKTOK_TOKEN_ENCRYPTION_KEY"].encode())
    with sqlite3.connect(db) as connection:
        connection.execute("""INSERT INTO tiktok_token
            (open_id,access_token,refresh_token,access_token_expires_at,refresh_token_expires_at,scope,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?)""", ("account", cipher.encrypt(b"sample-access").decode(),
            cipher.encrypt(b"sample-refresh").decode(), (now-timedelta(hours=1)).isoformat(),
            (now-timedelta(days=1)).isoformat(), "user.info.basic", now.isoformat(), now.isoformat()))


def test_health_ok_and_real_timestamps(db):
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(db) as connection:
        connection.execute("""INSERT INTO audit_logs(user_id,action,target,result,created_at)
                              VALUES (NULL,'manual_refresh','account','success: synced=0',?)""", (now,))
        connection.execute("""INSERT INTO import_jobs(platform,file_name,imported_count,skipped_count,warnings,created_at,status)
                              VALUES ('xiaohongshu','sample.csv',1,0,'[]',?,'committed')""", (now,))
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and body["redis"]["status"] == "not_used"
    assert body["last_tiktok_sync_at"] == now == body["last_import_at"]
    assert str(db) not in response.text
    with sqlite3.connect(db) as connection:
        assert not connection.execute("SELECT name FROM sqlite_master WHERE name='__health_probe'").fetchone()


def test_missing_and_corrupt_database_degraded_without_creation(db, monkeypatch, tmp_path):
    missing = tmp_path / "missing.db"
    monkeypatch.setenv("TIKTOK_DB_PATH", str(missing))
    response = TestClient(app).get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"]["status"] == "error"
    assert not missing.exists()
    missing.write_text("not a database")
    assert health_payload(missing)["status"] == "degraded"


def test_locked_db_is_degraded_and_recovers(db):
    with closing(sqlite3.connect(db)) as connection:
        connection.execute("BEGIN EXCLUSIVE")
        assert health_payload(db)["status"] == "degraded"
        connection.rollback()
    assert health_payload(db)["status"] == "ok"


def test_counts_and_monitor_failures(db, monkeypatch, capsys):
    add_expired_token(db)
    now = datetime.now(timezone.utc)
    with sqlite3.connect(db) as connection:
        for date in (now, now-timedelta(days=2)):
            connection.execute("""INSERT INTO import_jobs(platform,file_name,imported_count,skipped_count,warnings,created_at,status)
                VALUES ('video_channels','x.csv',0,1,'[]',?,'failed')""", (date.isoformat(),))
            connection.execute("""INSERT INTO audit_logs(action,target,result,created_at)
                VALUES ('import_csv','xiaohongshu','validation_failed',?)""", (date.isoformat(),))
    counts = operational_counts(db)
    assert counts["access_expired"] == counts["refresh_expired"] == 1
    assert counts["failed_batches_24h"] == counts["rejected_imports_24h"] == 1
    monkeypatch.setattr(health_check, "http_check", lambda url: (True, "ok"))
    assert health_check.run_checks("http://localhost", db, 0, 0) == 1
    output = capsys.readouterr().out
    assert "FAIL [tokens]" in output and "FAIL [imports]" in output
    assert "sample-access" not in output
    monkeypatch.setattr(health_check.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(100, 99, 1))
    assert health_check.run_checks("http://localhost", db, 1, 10) == 1
    assert "FAIL [disk]" in capsys.readouterr().out


def test_cron_cli_against_http_server(db):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            data = json.dumps(health_payload(db)).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data)
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = subprocess.run([sys.executable, "scripts/health_check.py", "--database", str(db),
                                 "--url", f"http://127.0.0.1:{server.server_port}",
                                 "--min-free-mb", "0", "--min-free-percent", "0"],
                                capture_output=True, text=True, timeout=15)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "PASS [database]" in result.stdout
    finally:
        server.shutdown()
        server.server_close()


def test_backup_wal_restore_retention_and_missing_source(db, tmp_path):
    add_expired_token(db)
    directory = tmp_path / "private-backups"
    directory.mkdir()
    expired = directory / "erp-20200101T000000Z-abcdef012345.sqlite3"
    expired.write_bytes(b"old")
    old = (datetime.now(timezone.utc)-timedelta(days=8)).timestamp()
    os.utime(expired, (old, old))
    unrelated = directory / "do-not-delete.txt"
    unrelated.write_text("keep")
    with closing(sqlite3.connect(db)) as active:
        active.execute("PRAGMA journal_mode=WAL")
        active.execute("INSERT INTO audit_logs(action,target,result,created_at) VALUES ('test','x','ok','2026-01-01')")
        active.commit()
        backup = backup_database(db, directory)
    assert backup.exists() and not expired.exists() and unrelated.exists()
    restored = tmp_path / "restored.db"
    with closing(sqlite3.connect(backup)) as source, closing(sqlite3.connect(restored)) as target:
        source.backup(target)
    assert probe_database(restored) is not None
    assert TokenStore(str(restored)).get("account").refresh_token == "sample-refresh"
    assert not list(directory.glob("*.partial"))
    with pytest.raises(ValueError):
        backup_database(tmp_path / "absent.db", directory)
    assert backup.exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX 600 permission and shell validation require Linux")
def test_shell_backup_permissions(db, tmp_path):
    result = subprocess.run(["sh", "scripts/backup_db.sh", "--database", str(db),
                             "--backup-dir", str(tmp_path / "backup")], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    saved = next((tmp_path / "backup").glob("*.sqlite3"))
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600


def test_server_rotation_requires_admin_and_preserves_decryptability(db):
    add_expired_token(db)
    password = secrets.token_urlsafe(20)
    UserStore(str(db)).create("owner", password, "admin")
    UserStore(str(db)).create("operator", password, "operator")
    old = os.environ["TIKTOK_TOKEN_ENCRYPTION_KEY"]
    new = Fernet.generate_key().decode()
    assert not rotate_account(db, "account", "owner", password, old, new)
    assert TokenStore(str(db)).get("account").access_token == "sample-access"
    with pytest.raises(PermissionError):
        rotate_account(db, "account", "operator", password, old, new, True)
    assert rotate_account(db, "account", "owner", password, old, new, True)
    with sqlite3.connect(db) as connection:
        row = connection.execute("SELECT refresh_token FROM tiktok_token WHERE open_id=?", ("account",)).fetchone()
        assert Fernet(new.encode()).decrypt(row[0].encode()) == b"sample-refresh"
    assert UserStore(str(db)).audit_list()[0]["result"] == "success:server_cli"

