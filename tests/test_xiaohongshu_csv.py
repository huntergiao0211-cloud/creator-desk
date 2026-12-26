import io
import json
import sqlite3
import secrets

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.standard import StandardMetricStore, SQL
from app.platforms import PlatformAdapter
from app.models.user import UserStore
from app.xiaohongshu import XiaohongshuCSVAdapter


@pytest.mark.parametrize("column", ["\u9605\u8bfb\u91cf", "\u89c2\u770b\u91cf", "\u6d4f\u89c8\u91cf"])
def test_view_mapping(column):
    adapter: PlatformAdapter = XiaohongshuCSVAdapter()
    rows = adapter.fetch_or_parse(io.BytesIO(f"\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,{column},\u70b9\u8d5e\u6570,\u8bc4\u8bba,\u8f6c\u53d1\n\u6d4b\u8bd5,2026/11/01,120,0,3,4\n".encode("utf-8-sig")))
    metric = adapter.normalize_to_standard(rows)[0]
    assert metric.view_count == 120 and metric.like_count == 0
    assert metric.comment_count == 3 and metric.share_count == 4
    assert metric.published_at.day == 1
    assert column in metric.source_note
    assert metric.platform == "xiaohongshu" and metric.source_type == "import"


def test_priority_and_custom_mapping():
    adapter = XiaohongshuCSVAdapter()
    metric = adapter.parse("\u6807\u9898,\u6d4f\u89c8\u91cf,\u89c2\u770b\u91cf,\u7b14\u8bb0\u9605\u8bfb\u91cf\uff08\u6b21\uff09\nA,100,50,12\n")[0]
    assert metric.view_count == 12
    adapter = XiaohongshuCSVAdapter({"view_count": ["\u81ea\u5b9a\u4e49\u9605\u8bfb"]})
    assert adapter.parse("\u6807\u9898,\u81ea\u5b9a\u4e49\u9605\u8bfb\nA,8\n")[0].view_count == 8


def test_aggregate_and_invalid_date():
    adapter = XiaohongshuCSVAdapter()
    metric = adapter.parse("\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,\u9605\u8bfb\u91cf,\u4e92\u52a8\u91cf\u5408\u8ba1\nA,\u9519\u8bef\u65e5\u671f,21,50\n")[0]
    assert metric.published_at is None
    assert (metric.like_count, metric.comment_count, metric.share_count) == (None, None, None)
    assert "\u4e92\u52a8\u91cf\u4e3a\u5408\u8ba1\u503c\uff0c\u672a\u62c6\u5206" in metric.source_note
    assert any("\u5408\u8ba1\u503c" in warning for warning in adapter.warnings)
    assert any("\u53d1\u5e03\u65f6\u95f4" in warning for warning in adapter.warnings)


def test_partial_details_are_not_discarded():
    adapter = XiaohongshuCSVAdapter()
    metric = adapter.parse("\u6807\u9898,\u9605\u8bfb\u91cf,\u70b9\u8d5e,\u4e92\u52a8\u91cf\nA,20,5,99\n")[0]
    assert metric.like_count == 5 and metric.share_count is None
    assert "\u672a\u62c6\u5206" not in metric.source_note


def test_missing_columns_and_numeric_validation():
    adapter = XiaohongshuCSVAdapter()
    assert adapter.parse("foo,bar\nx,y\n") == []
    assert adapter.skipped == 1 and adapter.warnings
    metrics = adapter.parse('\u6807\u9898,\u9605\u8bfb\u91cf\nA,"1,234"\nB,1.2\u4e07\nC,-5\nD,\u574f\u6570\u636e\n')
    assert [m.view_count for m in metrics] == [1234, 12000, None, None]
    assert len(adapter.warnings) >= 2


@pytest.mark.parametrize("legacy", [False, True])
def test_existing_database_migration_and_upsert(tmp_path, legacy):
    path = str(tmp_path / "data.db")
    with sqlite3.connect(path) as db:
        db.executescript(SQL.replace("UNIQUE(platform, video_id_or_title)", "UNIQUE(platform, video_id_or_title, fetched_at)") if legacy else SQL)
        db.execute("INSERT INTO standard_video_metrics VALUES ('tiktok','a','id','keep',NULL,1,2,3,4,'2026-01-01','api')")
    store = StandardMetricStore(path)
    adapter = XiaohongshuCSVAdapter()
    store.save(adapter.parse("\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,\u9605\u8bfb\u91cf\nA,2026/11/01,20\n"))
    store.save(adapter.parse("\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,\u89c2\u770b\u91cf\nA,2026-11-01,25\n"))
    rows = store.list("xiaohongshu")
    assert len(rows) == 1 and rows[0]["view_count"] == 25
    assert "\u89c2\u770b\u91cf" in rows[0]["source_note"]
    assert store.list("tiktok")[0]["title"] == "keep"


def test_upload_and_filter_with_tiktok_account(tmp_path, monkeypatch):
    path = str(tmp_path / "data.db")
    monkeypatch.setenv("TIKTOK_DB_PATH", path)
    UserStore(path).create("importer", secrets.token_urlsafe(24), "operator")
    client = TestClient(app)
    password = None
    # The endpoint is authenticated; attach a server-side session for this test user.
    from app.auth.security import start_session
    user = UserStore(path).by_username("importer")
    client.cookies.set("session_id", start_session(user))
    data = "\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,\u89c2\u770b\u91cf,\u4e92\u52a8\u91cf\n\u6d4b\u8bd5,2026-01-01,22,30\n".encode("utf-8-sig")
    for _ in range(2):
        response = client.post("/import/xiaohongshu", files={"file": ("notes.csv", data, "text/csv")})
        assert response.status_code == 200
        assert response.json()["imported"] == 1 and response.json()["skipped"] == 0
        assert response.json()["warnings"]
    rows = client.get("/tiktok/videos?platform=xiaohongshu&open_id=tiktok-account").json()
    assert len(rows) == 1 and rows[0]["view_count"] == 22
    assert rows[0]["like_count"] is None and "\u5408\u8ba1\u503c" in rows[0]["source_note"]
    result = client.post("/import/xiaohongshu", files={"file": ("unknown.csv", b"foo,bar\nx,y\n")}).json()
    assert result["imported"] == 0 and result["skipped"] == 1 and result["warnings"]
    response = client.post("/import/xiaohongshu", data={"column_mapping": json.dumps({"view_count": ["custom"]})}, files={"file": ("notes.csv", "\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,custom\nB,2026-01-01,31\n".encode())})
    assert response.status_code == 200
    assert client.post("/import/xiaohongshu", data={"column_mapping": "[]"}, files={"file": ("notes.csv", data)}).status_code == 400


def test_gb18030_and_blank_title():
    adapter = XiaohongshuCSVAdapter()
    rows = adapter.parse(io.BytesIO("\u6807\u9898,\u9605\u8bfb\u91cf\nA,10\n,8\n".encode("gb18030")))
    assert len(rows) == 1 and adapter.skipped == 1
    assert rows[0].view_count == 10

