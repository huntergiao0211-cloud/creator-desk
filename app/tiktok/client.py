"""HTTP client for TikTok OAuth endpoints."""

from __future__ import annotations

from typing import Any
import time

import httpx


AUTHORIZE_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
USER_INFO_URL = "https://open.tiktokapis.com/v2/user/info/"
SCOPES = "user.info.basic,video.list"
USER_INFO_FIELDS = (
    "open_id,display_name,avatar_url,follower_count,following_count,"
    "likes_count,video_count"
)


class TikTokAPIError(RuntimeError):
    """Raised when TikTok returns an unsuccessful OAuth response."""


class TikTokRateLimitError(TikTokAPIError):
    def __init__(self, error_code: Any, retry_after_seconds: int = 4) -> None:
        self.error_code = error_code
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"TikTok rate limit: {error_code}")


class TikTokClient:
    def __init__(
        self,
        client_key: str = "",
        client_secret: str = "",
        redirect_uri: str = "",
    ) -> None:
        self.client_key = client_key
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri

    def authorization_url(self, state: str) -> str:
        params = {
            "client_key": self.client_key,
            "response_type": "code",
            "scope": SCOPES,
            "redirect_uri": self.redirect_uri,
            "state": state,
        }
        return str(httpx.URL(AUTHORIZE_URL, params=params))

    def _post(self, data: dict[str, str], *, require_open_id: bool) -> dict[str, Any]:
        response = httpx.post(
            TOKEN_URL,
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
        return self._parse_token_response(response, require_open_id=require_open_id)

    def exchange_code(self, code: str) -> dict[str, Any]:
        return self._post(
            {
                "client_key": self.client_key,
                "client_secret": self.client_secret,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": self.redirect_uri,
            },
            require_open_id=True,
        )

    def refresh_access_token(self, refresh_token: str) -> dict[str, Any]:
        return self._post(
            {
                "client_key": self.client_key,
                "client_secret": self.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            require_open_id=False,
        )

    @staticmethod
    def _parse_token_response(
        response: httpx.Response, *, require_open_id: bool = True
    ) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise TikTokAPIError("TikTok returned invalid JSON") from exc
        if response.is_error:
            detail = payload.get("error_description") or payload.get("message") or str(payload)
            raise TikTokAPIError(f"TikTok OAuth request failed: {detail}")
        if payload.get("error"):
            detail = payload.get("error_description") or payload.get("error")
            raise TikTokAPIError(f"TikTok OAuth request failed: {detail}")
        required = ["access_token", "refresh_token"]
        if require_open_id:
            required.append("open_id")
        missing = [key for key in required if not payload.get(key)]
        if missing:
            raise TikTokAPIError("TikTok response missing: " + ", ".join(missing))
        return payload


class TikTokAPIClient(TikTokClient):
    """Client for authenticated TikTok Display API calls."""

    def get_user_info(self, access_token: str) -> dict[str, Any]:
        """Return TikTok's user-info payload using a bearer token.

        TikTok may report a scope error in a successful HTTP response. The
        payload is returned to the caller so the API layer can preserve any
        fields that were available and turn optional-field failures into a
        user-facing notice.
        """
        response = httpx.get(
            USER_INFO_URL,
            params={"fields": USER_INFO_FIELDS},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise TikTokAPIError("TikTok returned invalid JSON") from exc
        if response.is_error and not payload.get("error"):
            payload["error"] = {
                "code": str(response.status_code),
                "message": "TikTok user-info request failed",
            }
        return payload

    def fetch_video_list(
        self, access_token: str, cursor: str | int | None = None, max_count: int = 20
    ) -> dict[str, Any]:
        """Fetch one page of videos and return its cursor metadata.

        At most two retries are made after a 429 response, with 1 and 2 second
        delays. Pagination is deliberately left to the caller.
        """
        body: dict[str, Any] = {
            "fields": [
                "id",
                "title",
                "view_count",
                "like_count",
                "comment_count",
                "share_count",
                "create_time",
                "cover_image_url",
            ],
            "max_count": max_count,
        }
        if cursor is not None:
            body["cursor"] = cursor

        for attempt in range(3):
            response = httpx.post(
                "https://open.tiktokapis.com/v2/video/list/",
                json=body,
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=15,
            )
            try:
                payload = response.json()
            except ValueError as exc:
                raise TikTokAPIError("TikTok returned invalid JSON") from exc
            error = payload.get("error") or {}
            error_code = error.get("code") if isinstance(error, dict) else error
            error_code_text = str(error_code).lower()
            is_rate_limited = response.status_code == 429 or error_code_text in {
                "429",
                "rate_limit_exceeded",
                "rate_limited",
            } or ("rate" in error_code_text and "limit" in error_code_text)
            if is_rate_limited:
                if attempt < 2:
                    time.sleep(2**attempt)
                    continue
                raise TikTokRateLimitError(error_code or response.status_code, 4)
            if response.is_error or (
                error_code not in (None, "", 0, "0", "ok")
            ):
                detail = error.get("message") if isinstance(error, dict) else str(error)
                raise TikTokAPIError(f"TikTok video-list request failed: {detail}")
            data = payload.get("data") or {}
            return {
                "videos": data.get("videos") or [],
                "next_cursor": data.get("cursor"),
                "has_more": bool(data.get("has_more", False)),
            }
        raise TikTokAPIError("TikTok video-list request failed")
