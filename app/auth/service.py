"""Persistence and refresh coordination for TikTok OAuth tokens."""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.models.token import TikTokToken, TokenStore, utc_now
from app.tiktok.client import TikTokClient


def _settings_db_path() -> str:
    value = os.getenv("TIKTOK_DB_PATH") or os.getenv("DATABASE_PATH")
    if value:
        return value
    try:
        from app.config import get_settings
        settings = get_settings()
        for name in ("database_path", "db_path", "sqlite_path"):
            candidate = getattr(settings, name, None)
            if candidate:
                return str(candidate)
    except Exception:
        pass
    return "tiktok_tokens.db"


def resolve_db_path(db_path: str | os.PathLike[str] | None = None) -> str:
    path = str(db_path or _settings_db_path())
    if path != ":memory:":
        Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    return path


def init_db(db_path: str | os.PathLike[str] | None = None) -> None:
    TokenStore(resolve_db_path(db_path))


def _store(db_path: str | os.PathLike[str] | None = None) -> TokenStore:
    return TokenStore(resolve_db_path(db_path))


def get_token(open_id: str, db_path: str | os.PathLike[str] | None = None) -> TikTokToken | None:
    return _store(db_path).get(open_id)


def save_token(token: TikTokToken | dict[str, Any], db_path: str | os.PathLike[str] | None = None) -> TikTokToken:
    if isinstance(token, dict):
        token = TikTokToken(**token)
    store = _store(db_path)
    existing = store.get(token.open_id)
    if existing:
        token.created_at = existing.created_at
    token.updated_at = utc_now()
    store.upsert(token)
    return token


def _client_from_settings() -> TikTokClient:
    try:
        from app.config import get_settings
        settings = get_settings()
        return TikTokClient(
            client_key=getattr(settings, "tiktok_client_key", None) or getattr(settings, "client_key", None),
            client_secret=getattr(settings, "tiktok_client_secret", None) or getattr(settings, "client_secret", None),
            redirect_uri=getattr(settings, "tiktok_redirect_uri", None) or getattr(settings, "redirect_uri", None),
        )
    except Exception:
        return TikTokClient(os.getenv("TIKTOK_CLIENT_KEY", ""), os.getenv("TIKTOK_CLIENT_SECRET", ""), os.getenv("TIKTOK_REDIRECT_URI", ""))


def _expiry(payload: dict[str, Any], field: str, default_seconds: int) -> datetime:
    value = payload.get(field, default_seconds)
    if isinstance(value, (int, float)):
        return utc_now() + timedelta(seconds=float(value))
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _wait_for_refresh(store: TokenStore, open_id: str, timeout: float = 30.0) -> TikTokToken | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = store.get(open_id)
        if current is None or not current.refresh_in_progress:
            return current
        time.sleep(0.02)
    return store.get(open_id)


def refresh_token_if_needed(open_id: str, db_path: str | os.PathLike[str] | None = None, *, client: TikTokClient | None = None) -> TikTokToken | None:
    """Refresh an access token with ten minutes or less remaining."""
    store = _store(db_path)
    token = store.get(open_id)
    if token is None:
        return None
    if token.refresh_in_progress:
        return _wait_for_refresh(store, open_id)
    if token.access_token_expires_at > utc_now() + timedelta(minutes=10):
        return token
    if not store.claim_refresh(open_id):
        return _wait_for_refresh(store, open_id)
    try:
        active_client = client or _client_from_settings()
        payload = active_client.refresh_access_token(token.refresh_token)
        new_access = payload.get("access_token")
        new_refresh = payload.get("refresh_token")
        if not new_access or not new_refresh:
            raise ValueError("TikTok refresh response did not include both tokens")
        rotated = TikTokToken(
            open_id=open_id,
            access_token=str(new_access),
            refresh_token=str(new_refresh),
            access_token_expires_at=_expiry(payload, "expires_in", 24 * 60 * 60),
            refresh_token_expires_at=_expiry(payload, "refresh_expires_in", 365 * 24 * 60 * 60),
            scope=str(payload.get("scope") or token.scope),
        )
        rotated.created_at = token.created_at
        rotated.updated_at = utc_now()
        return store.complete_refresh(rotated)
    except Exception:
        store.clear_refresh_marker(open_id)
        raise
