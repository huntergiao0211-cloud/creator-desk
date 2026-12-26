"""Small operational checks; never create a missing database during a probe."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

REQUIRED_TABLES = {"users", "audit_logs", "tiktok_token", "videos",
                   "video_metrics_snapshots", "standard_video_metrics", "import_jobs"}


def connect_existing(path, *, readonly=False, timeout=2):
    uri = Path(path).expanduser().resolve().as_uri()
    return sqlite3.connect(uri + ("?mode=ro" if readonly else "?mode=rw"),
                           uri=True, timeout=timeout)


def database_reason(exc):
    code = getattr(exc, "sqlite_errorname", "DATABASE_ERROR")
    reasons = {
        "SQLITE_CANTOPEN": "Database unavailable: file missing or permissions denied",
        "SQLITE_READONLY": "Database is read-only",
        "SQLITE_FULL": "Database disk is full",
        "SQLITE_BUSY": "Database is locked",
        "SQLITE_LOCKED": "Database is locked",
        "SQLITE_CORRUPT": "Database integrity error",
        "SQLITE_NOTADB": "File is not a SQLite database",
    }
    return reasons.get(code, "Database unavailable or schema incomplete") + f" ({code})"


def probe_database(path):
    with closing(connect_existing(path)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not REQUIRED_TABLES <= tables:
            raise sqlite3.DatabaseError("schema incomplete")
        # A real main-database write, rolled back; a TEMP table would not test disk writes.
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS __health_probe(value INTEGER)")
            db.execute("INSERT INTO __health_probe VALUES (1)")
        finally:
            db.rollback()
        sync_times = [
            db.execute("SELECT MAX(fetched_at) FROM video_metrics_snapshots").fetchone()[0],
            db.execute("SELECT MAX(fetched_at) FROM standard_video_metrics WHERE platform='tiktok'").fetchone()[0],
            db.execute("""SELECT MAX(created_at) FROM audit_logs WHERE action='manual_refresh'
                          AND result LIKE 'success:%'""").fetchone()[0],
        ]
        last_import = db.execute("""SELECT MAX(created_at) FROM import_jobs
                                  WHERE status IN ('committed','legacy','rolled_back')""").fetchone()[0]
        return {"last_tiktok_sync_at": max(filter(None, sync_times), default=None),
                "last_import_at": last_import}


def health_payload(path):
    result = {"status": "ok", "app": {"status": "ok"},
              "database": {"status": "ok", "engine": "sqlite"},
              "redis": {"status": "not_used", "detail": "Single-instance deployment; Redis is not used"},
              "last_tiktok_sync_at": None, "last_import_at": None}
    try:
        result.update(probe_database(path))
    except (sqlite3.Error, OSError, ValueError) as exc:
        result["status"] = "degraded"
        result["database"] = {"status": "error", "engine": "sqlite", "detail": database_reason(exc)}
    return result


def operational_counts(path, now=None):
    now = now or datetime.now(timezone.utc)
    with closing(connect_existing(path, readonly=True)) as db:
        # Only expiration metadata is inspected. No token ciphertext or account IDs leave this function.
        expiries = db.execute("""SELECT access_token_expires_at, refresh_token_expires_at
                               FROM tiktok_token WHERE open_id IS NOT NULL""").fetchall()
        access_expired = refresh_expired = invalid_expiry = 0
        for access, refresh in expiries:
            try:
                def expired(value):
                    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    if date.tzinfo is None:
                        date = date.replace(tzinfo=timezone.utc)
                    return date <= now
                access_expired += int(expired(access))
                refresh_expired += int(expired(refresh))
            except (ValueError, TypeError, AttributeError):
                invalid_expiry += 1
        args = (now.isoformat(), now.isoformat())
        failed_batches = db.execute("""SELECT COUNT(*) FROM import_jobs WHERE status='failed'
            AND julianday(created_at) >= julianday(?) - 1 AND julianday(created_at) <= julianday(?)""", args).fetchone()[0]
        # Validation failures intentionally have no batch or business records; audit events cover them.
        rejected_imports = db.execute("""SELECT COUNT(*) FROM audit_logs WHERE action='import_csv'
            AND result NOT LIKE 'success:%'
            AND julianday(created_at) >= julianday(?) - 1 AND julianday(created_at) <= julianday(?)""", args).fetchone()[0]
        return dict(accounts=len(expiries), access_expired=access_expired, refresh_expired=refresh_expired,
                    invalid_expiry=invalid_expiry, failed_batches_24h=failed_batches,
                    rejected_imports_24h=rejected_imports)

