"""Read-only TikTok profile and video synchronization endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.auth.service import (
    get_token,
    refresh_token_if_needed,
    resolve_db_path,
)
from app.models.video import VideoStore
from app.tiktok.client import (
    TikTokAPIClient,
    TikTokAPIError,
    TikTokRateLimitError,
)
from app.scheduler import scheduler
from app.tiktok.adapter import TikTokAdapter
from app.models.standard import StandardMetricStore
from app.auth.security import operator_required, viewer_required
from app.models.user import User, UserStore


router = APIRouter(tags=["tiktok"])


def _audit(request: Request, user: User | None, action: str, target: str, result: str) -> None:
    UserStore(resolve_db_path()).audit(user.id if user else None, action, target, result, request.client.host if request.client else None)

@router.get('/data-sources/status')
def data_source_status(user: User | None = viewer_required):
    store = StandardMetricStore(resolve_db_path())
    result=[]
    for platform, label, source_type in [('tiktok','TikTok','api'),('video_channels','视频号','import'),('xiaohongshu','小红书','import')]:
        rows=store.list(platform=platform)
        times=[r.get('fetched_at') for r in rows if r.get('fetched_at')]
        published=[r.get('published_at') for r in rows if r.get('published_at')]
        result.append({'platform':platform,'label':label,'source_type':source_type,'source_label':'接口同步' if source_type=='api' else '手动导入','last_success_at':max(times) if times else None,'coverage_start':min(published) if published else None,'coverage_end':max(published) if published else None,'schedule':'手动刷新' if source_type=='api' else '上次导入时间'})
    return result

@router.get("/tiktok/sync/status")
def sync_status(open_id: str = Query(...), user: User | None = viewer_required) -> dict[str, Any]:
    state = scheduler.states.get(open_id)
    return {"open_id": open_id, "last_sync_at": state.last_sync_at if state else None, "status": state.status if state else "ok"}


def _token_for(open_id: str | None):
    return get_token(open_id) if open_id else None


def _error_code(payload: dict[str, Any]) -> Any:
    error = payload.get("error") or {}
    return error.get("code") if isinstance(error, dict) else error


def _is_success_code(code: Any) -> bool:
    return code in (None, "", 0, "0", "ok")


@router.get("/tiktok/profile")
def tiktok_profile(open_id: str | None = Query(default=None), user: User | None = viewer_required) -> dict[str, Any]:
    token = _token_for(open_id)
    if token is None:
        raise HTTPException(status_code=400, detail="open_id is required")
    try:
        token = refresh_token_if_needed(token.open_id)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="TikTok token invalid") from exc
    if token is None:
        raise HTTPException(status_code=400, detail="open_id is required")

    try:
        payload = TikTokAPIClient().get_user_info(token.access_token)
    except TikTokAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    user = ((payload.get("data") or {}).get("user") or {})
    success = _is_success_code(_error_code(payload))
    fields = {
        "display_name": user.get("display_name") if success else None,
        "avatar_url": user.get("avatar_url") if success else None,
        "follower_count": user.get("follower_count") if success else None,
        "following_count": user.get("following_count") if success else None,
        "likes_count": user.get("likes_count") if success else None,
        "video_count": user.get("video_count") if success else None,
    }
    missing_optional = any(fields[name] is None for name in fields if name.endswith("_count"))
    if not success or missing_optional:
        fields["notice"] = "部分字段需要额外权限"
    state = scheduler.states.get(token.open_id)
    fields["sync_status"] = state.status if state else "ok"
    fields["last_synced_at"] = state.last_sync_at if state else None
    return fields


@router.post("/tiktok/videos/sync")
def sync_tiktok_videos(
    request: Request,
    open_id: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    max_count: int = Query(default=20, ge=1),
    user: User | None = operator_required,
) -> dict[str, Any]:
    token = _token_for(open_id)
    if token is None:
        _audit(request, user, "manual_refresh", open_id or "unknown", "failure: token not found")
        raise HTTPException(status_code=404, detail="TikTok account token not found")
    try:
        token = refresh_token_if_needed(token.open_id)
    except Exception as exc:
        _audit(request, user, "manual_refresh", token.open_id, f"failure: token refresh: {exc}")
        raise HTTPException(status_code=401, detail="TikTok token invalid") from exc
    if token is None:
        _audit(request, user, "manual_refresh", open_id or "unknown", "failure: token not found")
        raise HTTPException(status_code=404, detail="TikTok account token not found")
    try:
        result = TikTokAdapter().fetch_or_parse(open_id=token.open_id, cursor=cursor, max_count=max_count)
    except TikTokRateLimitError as exc:
        _audit(request, user, "manual_refresh", token.open_id, "rate_limited")
        return {
            "error": "rate_limited",
            "retry_after_seconds": exc.retry_after_seconds,
        }
    except TikTokAPIError as exc:
        _audit(request, user, "manual_refresh", token.open_id, f"failure: {exc}")
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    try:
        store = VideoStore(resolve_db_path())
        synced = store.save_batch(token.open_id, result["videos"])
        standard = StandardMetricStore(resolve_db_path())
        standard.save(TikTokAdapter().normalize_to_standard({**result, "open_id": token.open_id}))
    except Exception as exc:
        _audit(request, user, "manual_refresh", token.open_id, f"failure: persist: {exc}")
        raise HTTPException(status_code=500, detail="video sync persistence failed") from exc
    _audit(request, user, "manual_refresh", token.open_id, f"success: synced={synced}")
    return {
        "synced": synced,
        "next_cursor": result["next_cursor"],
        "has_more": result["has_more"],
    }


@router.get("/tiktok/videos")
def list_tiktok_videos(open_id: str | None = Query(default=None), platform: str | None = Query(default=None), user: User | None = viewer_required) -> list[dict[str, Any]]:
    # A TikTok open_id does not identify a CSV import account.
    if platform and platform != "tiktok": return StandardMetricStore(resolve_db_path()).list(platform=platform)
    rows = VideoStore(resolve_db_path()).list_with_latest(open_id)
    state = scheduler.states.get(open_id or "")
    status = state.status if state else "ok"
    return [dict(row, platform="tiktok", source_type="api", sync_status=status) for row in rows]
