import httpx
import respx
import secrets
import os
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from datetime import timedelta

from app.auth import service
from app.config import get_settings
from app.main import app
from app.models.token import TikTokToken, utc_now
from app.models.user import UserStore


def _setup(tmp_path, monkeypatch):
    db = str(tmp_path / "auth.sqlite3")
    monkeypatch.setenv("TIKTOK_DB_PATH", db)
    monkeypatch.setenv("DATABASE_PATH", db)
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "key")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "secret")
    monkeypatch.setenv("TIKTOK_REDIRECT_URI", "http://localhost/callback")
    monkeypatch.setenv("TIKTOK_SANDBOX", "true")
    get_settings.cache_clear()
    users = UserStore(db)
    credentials = {name: secrets.token_urlsafe(18) for name in ("admin-user", "operator-user", "viewer-user")}
    admin = users.create("admin-user", credentials["admin-user"], "admin")
    operator = users.create("operator-user", credentials["operator-user"], "operator")
    viewer = users.create("viewer-user", credentials["viewer-user"], "viewer")
    now = utc_now()
    service.save_token(TikTokToken(
        open_id="open-1", access_token="access-1", refresh_token="refresh-1",
        access_token_expires_at=now + timedelta(hours=1),
        refresh_token_expires_at=now + timedelta(days=30),
        scope="user.info.basic,video.list", created_at=now, updated_at=now,
    ), db)
    return db, admin, operator, viewer, credentials


def _login(client, username, password):
    response = client.post("/auth/login", data={"username": username, "password": password})
    assert response.status_code == 200
    assert "session_id=" in response.headers.get("set-cookie", "")


def test_operator_cannot_manage_users_or_rotate_key(tmp_path, monkeypatch):
    _db, _admin, _operator, _viewer, credentials = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        _login(client, "operator-user", credentials["operator-user"])
        assert client.post("/admin/users", json={"username": "new", "password": "x", "role": "viewer"}).status_code == 403
        assert client.post("/admin/security/rotate-key").status_code == 403


@respx.mock
def test_operator_import_and_refresh_are_audited(tmp_path, monkeypatch):
    db, _admin, _operator, _viewer, credentials = _setup(tmp_path, monkeypatch)
    respx.post("https://open.tiktokapis.com/v2/video/list/").mock(return_value=httpx.Response(200, json={
        "data": {"videos": [{"id": "v1", "title": "Demo", "cover_image_url": "", "create_time": 1, "view_count": 1, "like_count": 2, "comment_count": 3, "share_count": 4}], "cursor": None, "has_more": False},
        "error": {"code": "ok"},
    }))
    with TestClient(app) as client:
        _login(client, "operator-user", credentials["operator-user"])
        imported = client.post("/import/video-channels", files={"file": ("data.csv", "标题,发布时间,播放量\nA,2024-01-01,1\n", "text/csv")})
        refreshed = client.post("/tiktok/videos/sync", params={"open_id": "open-1"})
    assert imported.status_code == 200
    assert refreshed.status_code == 200
    logs = UserStore(db).audit_list()
    actions = [entry["action"] for entry in logs]
    assert "import_csv" in actions
    assert "manual_refresh" in actions


def test_password_is_bcrypt_hash_and_viewer_cannot_import(tmp_path, monkeypatch):
    db, _admin, _operator, _viewer, credentials = _setup(tmp_path, monkeypatch)
    with UserStore(db)._connect() as connection:
        stored = connection.execute("SELECT password_hash FROM users WHERE username = ?", ("viewer-user",)).fetchone()[0]
    assert stored.startswith("$2")
    assert stored != credentials["viewer-user"]
    with TestClient(app) as client:
        _login(client, "viewer-user", credentials["viewer-user"])
        assert client.post("/import/video-channels", files={"file": ("data.csv", "标题\nA\n", "text/csv")}).status_code == 403


def test_admin_can_trigger_per_account_key_rotation_without_returning_key(tmp_path, monkeypatch):
    db, _admin, _operator, _viewer, credentials = _setup(tmp_path, monkeypatch)
    old_key = os.environ["TIKTOK_TOKEN_ENCRYPTION_KEY"]
    new_key = Fernet.generate_key().decode()
    monkeypatch.setenv("TIKTOK_TOKEN_ENCRYPTION_NEXT_KEY", new_key)
    import sqlite3
    with sqlite3.connect(db) as connection:
        before = connection.execute("SELECT access_token, refresh_token FROM tiktok_token WHERE open_id = ?", ("open-1",)).fetchone()
    with TestClient(app) as client:
        _login(client, "admin-user", credentials["admin-user"])
        response = client.post("/admin/security/rotate-key", json={"open_id": "open-1"})
    assert response.status_code == 200
    assert "key" not in response.text
    with sqlite3.connect(db) as connection:
        after = connection.execute("SELECT access_token, refresh_token FROM tiktok_token WHERE open_id = ?", ("open-1",)).fetchone()
    assert before != after
    assert old_key != new_key
