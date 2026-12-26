import asyncio
from app.scheduler import RequestBucket, SyncScheduler

def test_bucket_is_per_open_id():
    async def run():
        bucket = RequestBucket(limit=1)
        assert await bucket.allow("A")
        assert not await bucket.allow("A")
        assert await bucket.allow("B")
    asyncio.run(run())

def test_backoff_has_jitter(monkeypatch):
    values = iter([0.1, 0.8])
    monkeypatch.setattr("app.scheduler.random.uniform", lambda a, b: next(values))
    scheduler = SyncScheduler()
    async def run():
        await scheduler.run_account("A", lambda _: (_ for _ in ()).throw(RuntimeError("rate_limit_exceeded")))
        first = scheduler.states["A"].next_run_at
        scheduler.states["A"].next_run_at = 0
        await scheduler.run_account("A", lambda _: (_ for _ in ()).throw(RuntimeError("rate_limit_exceeded")))
        assert scheduler.states["A"].next_run_at != first
    asyncio.run(run())
