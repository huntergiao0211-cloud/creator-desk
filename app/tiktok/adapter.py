from datetime import datetime, timezone
from app.platforms import StandardVideoMetric
from app.auth.service import refresh_token_if_needed, get_token
from app.tiktok.client import TikTokAPIClient

class TikTokAdapter:
    platform_name = "tiktok"
    source_type = "api"
    def fetch_or_parse(self, raw=None, **kwargs):
        open_id = kwargs["open_id"]; token = refresh_token_if_needed(open_id)
        if token is None: raise ValueError("TikTok token not found")
        return TikTokAPIClient().fetch_video_list(token.access_token, kwargs.get("cursor"), kwargs.get("max_count", 20))
    def normalize_to_standard(self, raw):
        open_id = raw.get("open_id", "")
        now = datetime.now(timezone.utc)
        return [StandardVideoMetric("tiktok", open_id, str(v.get("id") or v.get("title")), v.get("title"), v.get("create_time"), v.get("view_count"), v.get("like_count"), v.get("comment_count"), v.get("share_count"), now, "api") for v in raw.get("videos", [])]
