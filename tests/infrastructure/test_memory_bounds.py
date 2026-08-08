"""Both of these structures are keyed by attacker-controlled values (phone
numbers, client IPs), so unbounded growth is a slow memory-exhaustion vector."""

import time
from unittest.mock import patch

from app.infrastructure.queue.asyncio_queue import AsyncioMessageQueue
from app.infrastructure.rate_limiter import InMemoryRateLimiter


def test_rate_limiter_evicts_expired_keys():
    limiter = InMemoryRateLimiter(max_per_minute=5)

    base = time.monotonic()
    with patch("app.infrastructure.rate_limiter.time.monotonic", return_value=base):
        for i in range(500):
            limiter.allow(f"+1555000{i:04d}")
    assert limiter.tracked_keys == 500

    # Well past both the window and the sweep interval — every key is now stale.
    with patch("app.infrastructure.rate_limiter.time.monotonic", return_value=base + 300):
        limiter.allow("+15559999999")

    assert limiter.tracked_keys == 1, "expired rate-limit keys were never evicted"


def test_rate_limiter_keeps_active_keys_during_sweep():
    limiter = InMemoryRateLimiter(max_per_minute=5)
    base = time.monotonic()

    with patch("app.infrastructure.rate_limiter.time.monotonic", return_value=base):
        limiter.allow("+15551111111")

    # Sweep fires, but this key was hit recently enough to still be in-window.
    with patch("app.infrastructure.rate_limiter.time.monotonic", return_value=base + 90):
        limiter.allow("+15551111111")
        assert limiter.allow("+15551111111")

    assert limiter.tracked_keys == 1


async def test_queue_releases_locks_once_idle():
    queue = AsyncioMessageQueue()

    async def noop() -> None:
        return None

    for i in range(200):
        await queue.enqueue(f"+1555000{i:04d}", noop)

    await queue.drain()

    assert queue.tracked_keys == 0, "per-key locks were retained after tasks completed"


async def test_queue_still_serializes_same_key_after_lock_reuse():
    """Reference counting must not break the ordering guarantee it wraps."""
    queue = AsyncioMessageQueue()
    order: list[int] = []

    def make(n: int):
        async def _task() -> None:
            import asyncio

            await asyncio.sleep(0.01 if n == 1 else 0)
            order.append(n)

        return _task

    for n in (1, 2, 3):
        await queue.enqueue("+15551234567", make(n))
    await queue.drain()

    assert order == [1, 2, 3]
    assert queue.tracked_keys == 0
