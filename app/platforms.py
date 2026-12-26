"""Shared contracts for API and file-import data sources."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

@dataclass
class StandardVideoMetric:
    platform: str
    account_name: str
    video_id_or_title: str
    title: str | None
    published_at: datetime | str | None
    view_count: int | None
    like_count: int | None
    comment_count: int | None
    share_count: int | None
    fetched_at: datetime | str
    source_type: str
    source_note: str | None = None

class PlatformAdapter(Protocol):
    platform_name: str
    source_type: str
    def fetch_or_parse(self, raw: Any = None, **kwargs: Any) -> Any: ...
    def normalize_to_standard(self, raw: Any) -> list[StandardVideoMetric]: ...
