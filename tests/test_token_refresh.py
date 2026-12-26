"""Tests for rotated TikTok refresh tokens and refresh coordination.

The token endpoint is intercepted with respx so no network call is made.  The
service itself is exercised through its public refresh_token_if_needed entry
point, with a small HTTP client double that posts to the mocked endpoint.
"""

from __future__ import annotations

from datetime import timedelta
import threading
import time

import httpx
import pytest
import respx

from app import auth as _auth_package  # noqa: F401  # make package import explicit
from app import auth
from app.auth import service
from app.models.token import TikTokToken, utc_now


TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"


class MockOAuthClient:
    """Synchronous client double that still exercises an HTTP token endpoint."""

    def __init__(self) -> None:
        self.refresh_arguments: list[str] = []
        self._lock = threading.Lock()

    def refresh_access_token(self, refresh_token: str) -> dict:
        with self._lock:
            self.refresh_arguments.append(refresh_token)
        response = httpx.post(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=5,
        )
        response.raise_for_status()
        return response.json()


def _seed_expiring_token(db_path: str, open_id: str = "open-123") -> TikTokToken:
    now = utc_now()
    token = TikTokToken(
        open_id=open_id,
        access_token="access-old",
        refresh_token="refresh-old",
        access_token_expires_at=now + timedelta(minutes=1),
        refresh_token_expires_at=now + timedelta(days=30),
        scope="user.info.basic,video.list",
        created_at=now,
        updated_at=now,
    )
    service.save_token(token, db_path)
    return token


def _configure_client(monkeypatch: pytest.MonkeyPatch, client: MockOAuthClient) -> None:
    """Inject the endpoint double without requiring application settings."""
    monkeypatch.setattr(service, "_client_from_settings", lambda: client)


@respx.mock

def test_refresh_rotates_refresh_token_and_updates_expiry(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = str(tmp_path / "tokens.sqlite3")
    monkeypatch.setenv("TIKTOK_DB_PATH", db_path)
    service.init_db(db_path)
    _seed_expiring_token(db_path)
    client = MockOAuthClient()
    _configure_client(monkeypatch, client)

    route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "access-new",
                "refresh_token": "refresh-rotated",
                "open_id": "open-123",
                "scope": "user.info.basic,video.list",
                "expires_in": 86400,
                "refresh_expires_in": 365 * 86400,
            },
        )
    )
    before = utc_now()
    refreshed = service.refresh_token_if_needed("open-123")
    after = utc_now()

    assert route.called
    assert route.call_count == 1
    assert client.refresh_arguments == ["refresh-old"]
    assert refreshed is not None
    assert refreshed.access_token == "access-new"
    assert refreshed.refresh_token == "refresh-rotated"
    assert before + timedelta(hours=23) < refreshed.access_token_expires_at < after + timedelta(days=2)
    assert before + timedelta(days=364) < refreshed.refresh_token_expires_at < after + timedelta(days=366)

    persisted = service.get_token("open-123", db_path)
    assert persisted is not None
    assert persisted.refresh_token == "refresh-rotated"
    assert persisted.refresh_in_progress is False


@respx.mock

def test_refresh_failure_clears_marker_and_preserves_old_tokens(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = str(tmp_path / "tokens.sqlite3")
    monkeypatch.setenv("TIKTOK_DB_PATH", db_path)
    service.init_db(db_path)
    _seed_expiring_token(db_path)
    client = MockOAuthClient()
    _configure_client(monkeypatch, client)

    route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(
            400,
            json={"error": "invalid_grant", "error_description": "expired refresh token"},
        )
    )

    with pytest.raises(Exception):
        service.refresh_token_if_needed("open-123")

    assert route.call_count == 1
    persisted = service.get_token("open-123", db_path)
    assert persisted is not None
    assert persisted.access_token == "access-old"
    assert persisted.refresh_token == "refresh-old"
    assert persisted.refresh_in_progress is False


@respx.mock

def test_concurrent_refreshes_execute_only_one_request(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = str(tmp_path / "tokens.sqlite3")
    monkeypatch.setenv("TIKTOK_DB_PATH", db_path)
    service.init_db(db_path)
    _seed_expiring_token(db_path)
    client = MockOAuthClient()
    _configure_client(monkeypatch, client)

    def delayed_response(request: httpx.Request) -> httpx.Response:
        # Keep the marker set long enough for the second worker to contend.
        time.sleep(0.15)
        return httpx.Response(
            200,
            json={
                "access_token": "access-concurrent",
                "refresh_token": "refresh-concurrent",
                "open_id": "open-123",
                "scope": "user.info.basic,video.list",
                "expires_in": 86400,
                "refresh_expires_in": 365 * 86400,
            },
        )

    route = respx.post(TOKEN_URL).mock(side_effect=delayed_response)
    results: list[TikTokToken | None] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker() -> None:
        try:
            result = service.refresh_token_if_needed("open-123")
            with lock:
                results.append(result)
        except BaseException as exc:  # pragma: no cover - assertion below reports it
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors
    assert len(results) == 2
    assert route.call_count == 1
    assert client.refresh_arguments == ["refresh-old"]
    assert all(result is not None for result in results)
    assert {result.refresh_token for result in results if result is not None} == {"refresh-concurrent"}

