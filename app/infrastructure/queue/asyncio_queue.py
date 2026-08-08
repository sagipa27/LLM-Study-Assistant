import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.infrastructure.observability import correlation_id

logger = logging.getLogger(__name__)


class AsyncioMessageQueue:
    """In-process task queue. Tasks sharing a key run under that key's asyncio.Lock,
    which serializes them in enqueue order and preserves per-conversation ordering
    without blocking the caller (enqueue schedules a background task and returns).

    Locks are reference-counted and dropped once the last task for a key finishes:
    keys are phone numbers, so retaining one Lock per number seen would grow
    without bound for the process lifetime.
    """

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._waiters: dict[str, int] = {}
        self._locks_guard = asyncio.Lock()
        self._pending: set[asyncio.Task[None]] = set()

    async def enqueue(self, key: str, task: Callable[[], Awaitable[None]]) -> None:
        lock = await self._acquire_lock_slot(key)

        async def _run() -> None:
            try:
                async with lock:
                    with correlation_id(key):
                        try:
                            await task()
                        except Exception:
                            logger.exception(
                                "Unhandled error processing queued task for key=%s", key
                            )
            finally:
                await self._release_lock_slot(key)

        running = asyncio.create_task(_run())
        self._pending.add(running)
        running.add_done_callback(self._pending.discard)

    async def _acquire_lock_slot(self, key: str) -> asyncio.Lock:
        async with self._locks_guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            self._waiters[key] = self._waiters.get(key, 0) + 1
            return lock

    async def _release_lock_slot(self, key: str) -> None:
        async with self._locks_guard:
            remaining = self._waiters.get(key, 1) - 1
            if remaining <= 0:
                self._waiters.pop(key, None)
                self._locks.pop(key, None)
            else:
                self._waiters[key] = remaining

    async def drain(self) -> None:
        """Waits for all currently-scheduled tasks to finish. Used on shutdown."""
        pending = list(self._pending)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    @property
    def tracked_keys(self) -> int:
        """Exposed for tests and monitoring — must return to 0 once idle."""
        return len(self._locks)
