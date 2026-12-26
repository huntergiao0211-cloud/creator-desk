"""FastAPI routes for TikTok OAuth authorization and callback."""

from __future__ import annotations

import secrets
import time
import random
import os
import sqlite3
from threading import Lock
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from starlette.responses import Response
from pydantic import BaseModel

from app.auth.service import resolve_db_path, save_token
from app.auth.security import (
    COOKIE_NAME,
    admin_required,
    end_session,
    operator_required,
    public_user,
    session_user,
    start_session,
    user_store,
)
from app.models.token import TikTokToken, utc_now
from app.models.token import TokenStore
from app.models.user import User
from app.tiktok.client import AUTHORIZE_URL, TikTokClient


router = APIRouter(prefix="/auth", tags=["auth"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])
_state_store: dict[str, float] = {}
_state_lock = Lock()
STATE_TTL_SECONDS = 10 * 60


async def _credentials(request: Request) -> tuple[str, str]:
    if "application/json" in request.headers.get("content-type", ""):
        payload = await request.json()
    else:
        payload = await request.form()
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    return username, password


@router.get("/me")
def me(request: Request):
    user = session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="login required")
    return public_user(user)


@router.post("/login")
async def login(request: Request, response: Response):
    username, password = await _credentials(request)
    store = user_store()
    user = store.verify(username, password)
    if user is None:
        store.audit(None, "login", username or "unknown", "failure", request.client.host if request.client else None)
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    session_id = start_session(user)
    response.set_cookie(COOKIE_NAME, session_id, httponly=True, samesite="lax", max_age=8 * 60 * 60)
    store.audit(user.id, "login", "session", "success", request.client.host if request.client else None)
    return {"user": public_user(user)}


@router.post("/logout")
def logout(request: Request, response):
    user = session_user(request)
    if user:
        user_store().audit(user.id, "logout", "session", "success", request.client.host if request.client else None)
    end_session(request.cookies.get(COOKIE_NAME))
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


@router.post("/bootstrap")
async def bootstrap(request: Request):
    """Create the one initial admin on a fresh local database."""
    store = user_store()
    if store.count():
        raise HTTPException(status_code=409, detail="users already provisioned")
    username, password = await _credentials(request)
    try:
        user = store.create(username, password, "admin")
    except (ValueError, sqlite3.IntegrityError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit(user.id, "user_bootstrap", user.username, "success", request.client.host if request.client else None)
    return {"user": public_user(user)}


class UserCreatePayload(BaseModel):
    username: str
    password: str
    role: str = "viewer"


class UserUpdatePayload(BaseModel):
    role: str | None = None
    is_active: bool | None = None


class KeyRotationPayload(BaseModel):
    open_id: str | None = None


@admin_router.get("/users")
def list_users(user=admin_required):
    return [public_user(item) for item in user_store().list()]


@admin_router.post("/users")
def create_user(payload: UserCreatePayload, request: Request, user=admin_required):
    store = user_store()
    try:
        created = store.create(payload.username, payload.password, payload.role)
    except (ValueError, sqlite3.IntegrityError) as exc:
        store.audit(user.id, "user_create", payload.username, f"failure: {exc}", request.client.host if request.client else None)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit(user.id, "user_create", created.username, "success", request.client.host if request.client else None)
    return public_user(created)


@admin_router.patch("/users/{user_id}")
def update_user(user_id: int, payload: UserUpdatePayload, request: Request, user=admin_required):
    store = user_store()
    try:
        updated = store.update(user_id, role=payload.role, is_active=payload.is_active)
    except ValueError as exc:
        store.audit(user.id, "user_update", str(user_id), f"failure: {exc}", request.client.host if request.client else None)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="user not found")
    store.audit(user.id, "user_update", str(user_id), "success", request.client.host if request.client else None)
    return public_user(updated)


@admin_router.get("/audit-logs")
def audit_logs(user=admin_required):
    return user_store().audit_list()


@admin_router.post("/security/rotate-key")
def rotate_key(request: Request, payload: KeyRotationPayload | None = None, user=admin_required):
    # The key stays in server-side environment/configuration; the API only
    # triggers the operation and records it, never returning key material.
    store = user_store()
    next_key = os.getenv("TIKTOK_TOKEN_ENCRYPTION_NEXT_KEY")
    if not next_key:
        try:
            next_key = getattr(_settings(), "token_encryption_next_key", None)
        except Exception:
            next_key = None
    target = payload.open_id if payload else None
    if target and not next_key:
        store.audit(user.id, "key_rotate", target, "failure: next key is not configured", request.client.host if request.client else None)
        raise HTTPException(status_code=503, detail="TIKTOK_TOKEN_ENCRYPTION_NEXT_KEY is required")
    if target:
        rotated = TokenStore(resolve_db_path()).rotate_one(target, next_key)
        if not rotated:
            store.audit(user.id, "key_rotate", target, "failure: token not found", request.client.host if request.client else None)
            raise HTTPException(status_code=404, detail="TikTok account token not found")
        result = "success"
        status = "rotated"
    else:
        result = "requested"
        status = "rotation_requested"
    store.audit(user.id, "key_rotate", target or "token_encryption_key", result, request.client.host if request.client else None)
    return {"status": status}


def _settings():
    from app.config import get_settings

    return get_settings()


def _setting(settings, *names: str, default: str = "") -> str:
    for name in names:
        value = getattr(settings, name, None)
        if value is not None:
            return str(value)
    return default


def _remember_state(state: str, ttl_seconds: int = STATE_TTL_SECONDS) -> None:
    now = time.time()
    with _state_lock:
        for key, created in list(_state_store.items()):
            if created + ttl_seconds < now:
                _state_store.pop(key, None)
        _state_store[state] = now


def _consume_state(state: str, ttl_seconds: int = STATE_TTL_SECONDS) -> bool:
    with _state_lock:
        created = _state_store.pop(state, None)
    return created is not None and created + ttl_seconds >= time.time()


def _prefix(value: str) -> str:
    # Always include an ellipsis so a short token is never returned in full.
    prefix_length = max(1, min(6, len(value) // 2))
    return f"{value[:prefix_length]}..."


@router.get("/tiktok")
def tiktok_authorize(user: User | None = operator_required) -> dict[str, str]:
    settings = _settings()
    state = secrets.token_urlsafe(32)
    _remember_state(state, int(getattr(settings, "auth_state_ttl_seconds", STATE_TTL_SECONDS)))
    params = {
        "client_key": _setting(settings, "tiktok_client_key", "client_key"),
        "response_type": "code",
        "scope": "user.info.basic,video.list",
        "redirect_uri": _setting(settings, "tiktok_redirect_uri", "redirect_uri"),
        "state": state,
    }
    return {"authorization_url": f"{AUTHORIZE_URL}?{urlencode(params, safe=',')}", "state": state}


@router.get("/tiktok/callback")
def tiktok_callback(request: Request, code: str = Query(...), state: str = Query(...), user: User | None = operator_required):
    settings = _settings()
    if not _consume_state(state, int(getattr(settings, "auth_state_ttl_seconds", STATE_TTL_SECONDS))):
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state")
    client = TikTokClient(
        client_key=_setting(settings, "tiktok_client_key", "client_key"),
        client_secret=_setting(settings, "tiktok_client_secret", "client_secret"),
        redirect_uri=_setting(settings, "tiktok_redirect_uri", "redirect_uri"),
    )
    try:
        payload = client.exchange_code(code)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="TikTok token exchange failed") from exc

    open_id = payload.get("open_id")
    access_token = payload.get("access_token")
    refresh_token = payload.get("refresh_token")
    if not open_id or not access_token or not refresh_token:
        raise HTTPException(status_code=502, detail="TikTok response is missing token fields")
    from datetime import timedelta

    now = utc_now()
    expires_in = int(payload.get("expires_in", 24 * 60 * 60)) - random.randint(0, 600)
    refresh_expires_in = int(payload.get("refresh_expires_in", 365 * 24 * 60 * 60))
    token = TikTokToken(
        open_id=str(open_id),
        access_token=str(access_token),
        refresh_token=str(refresh_token),
        access_token_expires_at=now + timedelta(seconds=expires_in),
        refresh_token_expires_at=now + timedelta(seconds=refresh_expires_in),
        scope=str(payload.get("scope") or "user.info.basic,video.list"),
    )
    save_token(token)
    result = {
        "open_id": token.open_id,
        "access_token_prefix": _prefix(token.access_token),
        "refresh_token_prefix": _prefix(token.refresh_token),
        "access_token_expires_at": token.access_token_expires_at.isoformat(),
        "refresh_token_expires_at": token.refresh_token_expires_at.isoformat(),
    }
    if "text/html" in request.headers.get("accept", ""):
        return RedirectResponse(url=f"/?open_id={token.open_id}", status_code=303)
    return result

