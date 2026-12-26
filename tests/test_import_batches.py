import csv
import io
import secrets
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.auth.security import start_session
from app.main import app
from app.models.import_batch import BatchStore
from app.models.standard import StandardMetricStore
from app.models.user import UserStore
from app.csv_validation import csv_download


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = str(tmp_path / "batches.db")
    monkeypatch.setenv("TIKTOK_DB_PATH", path)
    store = UserStore(path)
    clients = {}
    users = {}
    for name, role in [("owner", "operator"), ("other", "operator"), ("admin", "admin"), ("viewer", "viewer")]:
        users[name] = store.create(name, secrets.token_urlsafe(24), role)
        clients[name] = TestClient(app)
        clients[name].cookies.set("session_id", start_session(users[name]))
    yield path, clients, users
    for client in clients.values():
        client.close()


def upload(client, content=None, **kwargs):
    return client.post(
        "/import/video-channels",
        files={"file": ("data.csv", content or "\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,\u64ad\u653e\u91cf\n\u6d4b\u8bd5\u4f5c\u54c1,2026-01-01,10\n", "text/csv")},
        **kwargs,
    )


def rows(path):
    return StandardMetricStore(path).list("video_channels")


@pytest.mark.parametrize("platform,view", [("video-channels", "\u64ad\u653e\u91cf"), ("xiaohongshu", "\u9605\u8bfb\u91cf")])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "gbk"])
def test_encodings_and_templates(env, platform, view, encoding):
    path, clients, _ = env
    data = f"\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,{view},\u70b9\u8d5e\u6570\n\u4e2d\u6587\u6807\u9898,2026/01/02,42,6\n".encode(encoding)
    response = clients["owner"].post(f"/import/{platform}", files={"file": ("DATA.CSV", data)})
    assert response.status_code == 200
    assert response.json()["import_batch_id"]
    metric = StandardMetricStore(path).list()[0]
    assert metric["title"] == "\u4e2d\u6587\u6807\u9898" and metric["view_count"] == 42
    template = clients["owner"].get(f"/import/templates/{platform.replace('-', '_')}.csv")
    assert template.status_code == 200
    assert len(list(csv.reader(io.StringIO(template.content.decode("utf-8-sig"))))) == 2


def test_validation_no_write_then_explicit_skip(env):
    path, clients, users = env
    data = "\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,\u64ad\u653e\u91cf\n\u597d,2026-01-01,10\n\u574f,\u4e0d\u662f\u65f6\u95f4,xx\n"
    preflight = clients["owner"].post("/import/video-channels/validate", files={"file": ("x.csv", data)}).json()
    assert preflight["total"] == 2 and preflight["valid"] == 1
    assert {"row": 3, "column": "\u64ad\u653e\u91cf", "reason": "\u4e0d\u662f\u6570\u5b57"} in preflight["errors"]
    assert upload(clients["owner"], data).status_code == 422
    assert rows(path) == []
    assert BatchStore(path).history(users["owner"]) == []
    response = upload(clients["owner"], data, data={"skip_errors": "true"})
    assert response.json()["imported"] == 1 and response.json()["skipped"] == 1
    history = clients["owner"].get("/import/history").json()[0]
    assert history["error_count"] == 1 and history["imported_by"] == "owner"
    assert history["can_rollback"]


def test_unknown_columns_and_report_privacy(env):
    path, clients, _ = env
    data = "=\u64ad\u653e\u91cf,foo\nnot-a-number,PRIVATE-CONTENT\n"
    response = upload(clients["owner"], data)
    assert response.status_code == 422
    assert {"row": 1, "column": "\u89c6\u9891\u63cf\u8ff0", "reason": "\u7f3a\u5c11\u5fc5\u586b\u5217"} in response.json()["errors"]
    report = clients["owner"].post("/import/video-channels/errors.csv", files={"file": ("x.csv", data)})
    text = report.content.decode("utf-8-sig")
    assert "'=\u64ad\u653e\u91cf" in text
    assert "PRIVATE-CONTENT" not in text and "not-a-number" not in text
    assert rows(path) == []
    for value in ["=X", "+X", "-X", "@X", "  =X"]:
        assert "'" + value in csv_download([[value]]).decode("utf-8-sig")


def test_rollback_permission_audit_and_restore(env):
    path, clients, _ = env
    first = upload(clients["owner"]).json()["import_batch_id"]
    assert clients["other"].post(f"/import/batches/{first}/rollback").status_code == 403
    assert clients["viewer"].post(f"/import/batches/{first}/rollback").status_code == 403
    assert rows(path)
    second = upload(clients["owner"], "\u6807\u9898,\u53d1\u5e03\u65f6\u95f4,\u64ad\u653e\u91cf\n\u6d4b\u8bd5\u4f5c\u54c1,2026-01-01,99\n\u53e6\u4e00\u4e2a,2026-01-02,7\n").json()["import_batch_id"]
    assert clients["owner"].post(f"/import/batches/{first}/rollback").status_code == 409
    assert rows(path)[0]["import_batch_id"] == second
    assert clients["admin"].post(f"/import/batches/{second}/rollback").status_code == 200
    assert len(rows(path)) == 1 and rows(path)[0]["view_count"] == 10
    assert rows(path)[0]["import_batch_id"] == first
    assert clients["owner"].post(f"/import/batches/{first}/rollback").status_code == 200
    assert rows(path) == []
    assert clients["owner"].post(f"/import/batches/{first}/rollback").status_code == 409
    logs = UserStore(path).audit_list()
    assert any(r["action"] == "import_rollback" and r["result"] == "success" for r in logs)


def test_limits_and_auth(env):
    path, clients, _ = env
    assert upload(TestClient(app)).status_code == 401
    assert upload(clients["viewer"]).status_code == 403
    assert clients["owner"].post("/import/video-channels", files={"file": ("x.txt", b"x")}).status_code == 400
    assert upload(clients["owner"], b"x" * (10 * 1024 * 1024 + 1)).status_code == 413
    assert upload(clients["owner"], b"\xff\xff\xff").status_code == 400
    assert rows(path) == []


def test_concurrent_double_rollback(env):
    path, clients, users = env
    batch = upload(clients["owner"]).json()["import_batch_id"]

    def run():
        try:
            BatchStore(path).rollback(batch, users["owner"], None)
            return 200
        except Exception as exc:
            return getattr(exc, "status_code", 500)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: run(), range(2))) == [200, 409]
    assert rows(path) == []

