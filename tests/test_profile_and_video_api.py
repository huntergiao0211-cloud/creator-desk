from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import respx
from fastapi.testclient import TestClient

from app.auth import service
from app.config import get_settings
from app.main import app
from app.models.token import TikTokToken, utc_now
from app.models.video import VideoStore


def _seed(tmp_path, monkeypatch):
    db = str(tmp_path / "tokens.sqlite3")
    monkeypatch.setenv("TIKTOK_DB_PATH", db)
    monkeypatch.setenv("DATABASE_PATH", db)
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "key")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "secret")
    monkeypatch.setenv("TIKTOK_REDIRECT_URI", "http://localhost/callback")
    monkeypatch.setenv("TIKTOK_SANDBOX", "true")
    get_settings.cache_clear()
    now = utc_now()
    service.save_token(TikTokToken(
        open_id="open-1", access_token="access-1", refresh_token="refresh-1",
        access_token_expires_at=now + timedelta(hours=1),
        refresh_token_expires_at=now + timedelta(days=30),
        scope="user.info.basic,video.list", created_at=now, updated_at=now,
    ), db)
    return db


@respx.mock
def test_profile_parses_basic_fields(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    route = respx.get("https://open.tiktokapis.com/v2/user/info/").mock(
        return_value=httpx.Response(200, json={"data": {"user": {
            "display_name": "Demo", "avatar_url": "https://img/avatar.jpg",
            "follower_count": 12,
        }}, "error": {"code": "ok"}})
    )
    with TestClient(app) as client:
        response = client.get("/tiktok/profile", params={"open_id": "open-1"})
    assert response.status_code == 200
    assert response.json()["display_name"] == "Demo"
    assert response.json()["follower_count"] == 12
    assert route.calls[0].request.headers["authorization"] == "Bearer access-1"
    assert parse_qs(urlparse(str(route.calls[0].request.url)).query)["fields"]


@respx.mock
def test_video_sync_posts_json_array_and_lists_latest(tmp_path, monkeypatch):
    db = _seed(tmp_path, monkeypatch)
    route = respx.post("https://open.tiktokapis.com/v2/video/list/").mock(
        return_value=httpx.Response(200, json={"data": {"videos": [{
            "id": "v1", "title": "Video", "cover_image_url": "cover",
            "create_time": 123, "view_count": 10, "like_count": 2,
            "comment_count": 1, "share_count": 3,
        }], "cursor": "next", "has_more": True}, "error": {"code": "ok"}})
    )
    with TestClient(app) as client:
        response = client.post("/tiktok/videos/sync", params={"open_id": "open-1"})
        listed = client.get("/tiktok/videos", params={"open_id": "open-1"})
    assert response.json()["synced"] == 1
    assert response.json()["next_cursor"] == "next"
    assert listed.json()[0]["view_count"] == 10
    payload = route.calls[0].request.content
    assert b'"fields"' in payload and b'"max_count":20' in payload
    assert VideoStore(db).list_with_latest("open-1")[0]["share_count"] == 3
