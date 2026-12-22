"""Fixed-window rate limiter: in-memory for dev/tests, Redis when REDIS_URL is set."""

import time
from typing import Protocol


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        """Record one attempt. Returns False if the limit is exceeded."""
        ...


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._buckets: dict[str, tuple[int, float]] = {}

    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        count, reset_at = self._buckets.get(key, (0, now + window_seconds))
        if now >= reset_at:
            count, reset_at = 0, now + window_seconds
        count += 1
        self._buckets[key] = (count, reset_at)
        if len(self._buckets) > 50_000:  # crude memory bound
            self._buckets = {k: v for k, v in self._buckets.items() if v[1] > now}
        return count <= limit


class RedisRateLimiter:
    def __init__(self, url: str) -> None:
        import redis.asyncio as aioredis

        self._redis = aioredis.from_url(url)

    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        k = f"rl:{key}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(k)
            pipe.expire(k, window_seconds, nx=True)
            count, _ = await pipe.execute()
        return int(count) <= limit

    async def close(self) -> None:
        await self._redis.aclose()
