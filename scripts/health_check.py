"""Cron-friendly checks. Exit 0 = healthy, 1 = any check failed, 2 = bad arguments."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sys
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.operations import database_reason, operational_counts, probe_database
import sqlite3


def http_check(url):
    try:
        with urlopen(url.rstrip("/") + "/health", timeout=8) as response:
            payload = json.load(response)
    except HTTPError as exc:
        try:
            payload = json.load(exc)
        except (ValueError, OSError):
            return False, f"/health returned HTTP {exc.code}"
        finally:
            exc.close()
    except (URLError, OSError, ValueError):
        return False, "/health unreachable or invalid JSON; check app process, port and proxy"
    if not isinstance(payload, dict):
        return False, "/health returned an invalid response"
    if payload.get("status") != "ok":
        return False, "/health degraded; check database availability, locks and disk space"
    return True, "app and configured components are healthy"


def run_checks(url, database, min_free_mb=1024, min_free_percent=10):
    checks = [("http", *http_check(url))]
    try:
        probe_database(database)
        checks.append(("database", True, "existing database schema and write probe passed"))
    except (sqlite3.Error, OSError, ValueError) as exc:
        checks.append(("database", False, database_reason(exc)))
    try:
        usage = shutil.disk_usage(Path(database).resolve().parent)
        mb, percent = usage.free / 1024**2, usage.free * 100 / usage.total
        ok = mb >= min_free_mb and percent >= min_free_percent
        checks.append(("disk", ok, f"free={mb:.0f}MB ({percent:.1f}%); minimum={min_free_mb}MB/{min_free_percent}%"))
    except OSError:
        checks.append(("disk", False, "cannot inspect database filesystem"))
    try:
        counts = operational_counts(database)
        expired = counts["access_expired"] + counts["refresh_expired"] + counts["invalid_expiry"]
        checks.append(("tokens", expired == 0,
                       f"accounts={counts['accounts']}, expired access={counts['access_expired']}, "
                       f"expired refresh={counts['refresh_expired']}, invalid expiry={counts['invalid_expiry']}; "
                       "expired access needs refresh; expired refresh needs administrator reauthorization"))
        failures = counts["failed_batches_24h"] + counts["rejected_imports_24h"]
        checks.append(("imports", failures == 0,
                       f"last 24h failed batches={counts['failed_batches_24h']}, "
                       f"rejected/failed import events={counts['rejected_imports_24h']}; "
                       "check CSV validation report and administrator audit logs"))
    except (sqlite3.Error, OSError, ValueError) as exc:
        checks.append(("tokens/imports", False, database_reason(exc)))
    for name, ok, message in checks:
        print(f"{'PASS' if ok else 'FAIL'} [{name}] {message}")
    return 0 if all(ok for _, ok, _ in checks) else 1


def main():
    # Compose injects env; standalone invocation loads the untracked local .env.
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("HEALTH_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--database", default=os.getenv("TIKTOK_DB_PATH") or os.getenv("DATABASE_PATH", "tiktok_tokens.db"))
    parser.add_argument("--min-free-mb", type=int, default=int(os.getenv("MIN_FREE_MB", "1024")))
    parser.add_argument("--min-free-percent", type=float, default=float(os.getenv("MIN_FREE_PERCENT", "10")))
    args = parser.parse_args()
    if args.min_free_mb < 0 or not 0 <= args.min_free_percent <= 100:
        parser.error("disk thresholds must be non-negative; percent must be <= 100")
    return run_checks(args.url, args.database, args.min_free_mb, args.min_free_percent)


if __name__ == "__main__":
    raise SystemExit(main())

