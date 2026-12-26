"""Controlled per-account scheduler and request buckets."""
from __future__ import annotations
import asyncio, random, time
from dataclasses import dataclass
from datetime import datetime, timezone
from app.auth.service import resolve_db_path
from app.models.token import TokenStore

class RequestBucket:
    def __init__(self, limit: int = 40): self.limit, self._state, self._lock = limit, {}, asyncio.Lock()
    async def allow(self, open_id: str) -> bool:
        async with self._lock:
            now = time.time(); start, count = self._state.get(open_id, (now, 0))
            if now - start >= 3600: start, count = now, 0
            if count >= self.limit: self._state[open_id] = (start, count); return False
            self._state[open_id] = (start, count + 1); return True

@dataclass
class SyncState:
    failures: int = 0
    next_run_at: float = 0
    status: str = "ok"
    last_sync_at: str | None = None

class SyncScheduler:
    def __init__(self, interval_minutes: int = 60):
        self.interval = interval_minutes * 60; self.bucket = RequestBucket(); self.states = {}; self.semaphore = asyncio.Semaphore(2)
    async def run_account(self, open_id: str, sync_callable):
        state = self.states.setdefault(open_id, SyncState())
        if state.status == "sync_error" or time.time() < state.next_run_at: return False
        async with self.semaphore:
            try:
                await sync_callable(open_id)
                state.failures = 0; state.status = "ok"; state.last_sync_at = datetime.now(timezone.utc).isoformat(); state.next_run_at = time.time() + self.interval
                return True
            except Exception as exc:
                state.failures += 1; state.status = "sync_error" if state.failures >= 3 else "backoff"
                delay = (300 if "429" in str(exc) or "rate" in str(exc).lower() else (60, 300, 900)[min(state.failures-1, 2)]) + random.uniform(0, 1)
                state.next_run_at = time.time() + delay
                return False
    async def sleep_with_jitter(self, seconds: float) -> None:
        await asyncio.sleep(seconds + random.uniform(0, 1))

scheduler = SyncScheduler()
