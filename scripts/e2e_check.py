"""Run the sandbox end-to-end checks against a running local API."""
from __future__ import annotations
import os, sqlite3, sys
from datetime import datetime, timezone, timedelta
import httpx
from app.auth.service import refresh_token_if_needed, resolve_db_path

BASE = os.getenv("E2E_BASE_URL", "http://127.0.0.1:8000")
def report(n, ok, message=""):
    print(f"Step {n}: {'PASS' if ok else 'FAIL'}{(' - ' + message) if message else ''}")
    return ok
def main():
    required = ["TIKTOK_CLIENT_KEY","TIKTOK_CLIENT_SECRET","TIKTOK_REDIRECT_URI","TIKTOK_SANDBOX","TIKTOK_TOKEN_ENCRYPTION_KEY"]
    if not report(1, all(os.getenv(k) for k in required), "检查 .env / scope 审核状态"):
        return 1
    open_id = os.getenv("E2E_OPEN_ID")
    db = resolve_db_path(); con = sqlite3.connect(db); row = con.execute("SELECT open_id, access_token_expires_at FROM tiktok_token WHERE open_id=?", (open_id,)).fetchone()
    if not report(2, row is not None and datetime.fromisoformat(row[1]) > datetime.now(timezone.utc), "token 失效或数据库为空"): return 1
    open_id = row[0]; client = httpx.Client(base_url=BASE, timeout=30)
    try:
        profile = client.get("/tiktok/profile", params={"open_id": open_id})
        data = profile.json() if profile.headers.get("content-type", "").startswith("application/json") else {}
        if not report(3, profile.is_success and bool(data.get("display_name")), "user.info.basic 可能仍在审核中 / token 失效"): return 1
        sync = client.post("/tiktok/videos/sync", params={"open_id": open_id}).json()
        if sync.get("error") == "rate_limited": report(4, False, "限流，请稍后重试"); return 1
        report(4, sync.get("synced", 0) >= 1, "该账号暂无视频" if sync.get("synced", 0) == 0 else "")
        videos = client.get("/tiktok/videos", params={"open_id": open_id}).json()
        if not report(5, bool(videos) and "view_count" in videos[0], "fields 格式错误或暂无视频"): return 1
    finally: client.close()
    con.execute("UPDATE tiktok_token SET access_token_expires_at=? WHERE open_id=?", ((datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat(), open_id)); con.commit(); con.close()
    before = service.get_token(open_id).refresh_token
    refreshed = refresh_token_if_needed(open_id)
    return 0 if report(6, refreshed is not None and refreshed.refresh_token != before, "refresh token 失效或限流") else 1
if __name__ == "__main__": sys.exit(main())
