"""Session cookies and small role dependencies used by the HTTP routes."""

from __future__ import annotations

import secrets
from threading import Lock

from fastapi import Depends, HTTPException, Request

from app.auth.service import resolve_db_path
from app.models.user import User, UserStore


COOKIE_NAME = "session_id"
_sessions: dict[str, int] = {}
_sessions_lock = Lock()


def user_store() -> UserStore:
    return UserStore(resolve_db_path())


def public_user(user: User) -> dict[str, object]:
    return {"id": user.id, "username": user.username, "role": user.role, "is_active": user.is_active, "created_at": user.created_at}


def session_user(request: Request) -> User | None:
    session_id = request.cookies.get(COOKIE_NAME)
    if not session_id:
        return None
    with _sessions_lock:
        user_id = _sessions.get(session_id)
    if user_id is None:
        return None
    user = user_store().get(user_id)
    if user is None or not user.is_active:
        with _sessions_lock:
            _sessions.pop(session_id, None)
        return None
    return user


def start_session(user: User) -> str:
    session_id = secrets.token_urlsafe(32)
    with _sessions_lock:
        _sessions[session_id] = user.id
    return session_id


def end_session(session_id: str | None) -> None:
    if session_id:
        with _sessions_lock:
            _sessions.pop(session_id, None)


def require_roles(*roles: str, allow_empty_db: bool = False):
    def dependency(request: Request) -> User | None:
        user = session_user(request)
        if user is None:
            # Compatibility for an unprovisioned local instance. Create the
            # first admin through /auth/bootstrap, then all routes require login.
            if allow_empty_db and user_store().count() == 0:
                return None
            raise HTTPException(status_code=401, detail="login required")
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="insufficient permissions")
        return user

    return Depends(dependency)


viewer_required = require_roles("viewer", "operator", "admin", allow_empty_db=True)
operator_required = require_roles("operator", "admin", allow_empty_db=True)
admin_required = require_roles("admin")


__all__ = ["COOKIE_NAME", "admin_required", "end_session", "operator_required", "public_user", "session_user", "start_session", "user_store", "viewer_required"]
