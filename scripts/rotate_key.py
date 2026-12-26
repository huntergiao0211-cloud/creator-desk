"""Server-only, per-account MultiFernet migration. Defaults to a dry run."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from getpass import getpass
import os
from pathlib import Path
import sqlite3
import sys

import bcrypt
from cryptography.fernet import Fernet, MultiFernet, InvalidToken

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.operations import connect_existing


def build_rotator(current_key: str, new_key: str) -> MultiFernet:
    return MultiFernet([Fernet(new_key.encode()), Fernet(current_key.encode())])


def rotate_account(path, open_id, username, password, current_key, new_key, apply=False):
    if current_key == new_key:
        raise ValueError("New key must differ")
    rotator = build_rotator(current_key, new_key)
    with closing(connect_existing(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        user = db.execute("SELECT id,password_hash,role,is_active FROM users WHERE username=?", (username,)).fetchone()
        if not user or not user[3] or user[2] != 'admin':
            raise PermissionError("Active admin required")
        if not bcrypt.checkpw(password.encode(), user[1].encode()):
            raise PermissionError("Invalid admin credentials")
        row = db.execute("""SELECT access_token,refresh_token,refresh_in_progress FROM tiktok_token
                            WHERE open_id=?""", (open_id,)).fetchone()
        if not row or row[2]:
            raise ValueError("Account missing or refresh in progress")
        access = rotator.rotate(row[0].encode()).decode()
        refresh = rotator.rotate(row[1].encode()).decode()
        if apply:
            db.execute("UPDATE tiktok_token SET access_token=?,refresh_token=?,updated_at=? WHERE open_id=?",
                       (access, refresh, datetime.now(timezone.utc).isoformat(), open_id))
            db.execute("INSERT INTO audit_logs(user_id,action,target,result,ip,created_at) VALUES (?,?,?,?,?,?)",
                       (user[0], 'key_rotate', open_id, 'success:server_cli', None, datetime.now(timezone.utc).isoformat()))
        else:
            db.rollback()
    return apply


def main():
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open-id", required=True)
    parser.add_argument("--admin-user", required=True)
    parser.add_argument("--apply", action="store_true", help="Write rotated ciphertext; default is dry run")
    parser.add_argument("--database", default=os.getenv("TIKTOK_DB_PATH") or os.getenv("DATABASE_PATH", "tiktok_tokens.db"))
    args = parser.parse_args()
    try:
        rotate_account(args.database, args.open_id, args.admin_user, getpass("Admin password: "),
                       os.environ["TIKTOK_TOKEN_ENCRYPTION_KEY"], os.environ["TIKTOK_TOKEN_ENCRYPTION_NEXT_KEY"], args.apply)
        print("PASS rotation committed" if args.apply else "PASS dry run; no token changes")
        return 0
    except (PermissionError, ValueError, KeyError, sqlite3.Error, OSError, InvalidToken):
        print("FAIL rotation; verify admin credentials, server keys, account and refresh lock")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

