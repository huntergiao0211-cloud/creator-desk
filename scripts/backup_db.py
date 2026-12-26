"""SQLite online backup helper used by backup_db.sh; no credentials are copied."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.operations import connect_existing

NAME = re.compile(r"erp-\d{8}T\d{6}Z-[a-f0-9]{12}\.sqlite3$")


def backup_database(database, directory, *, now=None):
    source = Path(database).expanduser().resolve()
    target = Path(directory).expanduser().resolve()
    root = Path(__file__).resolve().parents[1]
    for public in (root / "static", root / "templates"):
        if target == public or public in target.parents:
            raise ValueError("Backup directory must not be web accessible")
    if not source.is_file():
        raise ValueError("Source database does not exist")
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    now = now or datetime.now(timezone.utc)
    final = target / f"erp-{now:%Y%m%dT%H%M%SZ}-{uuid4().hex[:12]}.sqlite3"
    partial = final.with_suffix(".partial")
    fd = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    deadline = time.monotonic() + 120
    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError("Backup timed out; database may be locked")
    try:
        with closing(connect_existing(source, readonly=True)) as src, closing(sqlite3.connect(partial)) as dest:
            src.backup(dest, pages=256, progress=progress, sleep=0.1)
            if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Backup integrity check failed")
        os.chmod(partial, 0o600)
        with partial.open("r+b") as saved:
            os.fsync(saved.fileno())
        partial.replace(final)
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    # Only prune this script's completed backups, after a new verified backup exists.
    cutoff = now.timestamp() - 7 * 86400
    for old in target.iterdir():
        if old != final and NAME.fullmatch(old.name) and not old.is_symlink() and old.is_file():
            if old.stat().st_mtime < cutoff:
                old.unlink()
    return final


def main():
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=os.getenv("TIKTOK_DB_PATH") or os.getenv("DATABASE_PATH", "tiktok_tokens.db"))
    parser.add_argument("--backup-dir", default=os.getenv("BACKUP_DIR", "/backups"))
    args = parser.parse_args()
    try:
        result = backup_database(args.database, args.backup_dir)
        print(f"PASS backup: {result.name}; integrity verified; retention=7 days")
        if os.name != "posix":
            print("NOTE: Windows cannot enforce POSIX 600; verify permissions on the Linux deployment host")
        return 0
    except (sqlite3.Error, OSError, ValueError, TimeoutError) as exc:
        print(f"FAIL backup ({type(exc).__name__}); check database access, disk space and backup directory")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

