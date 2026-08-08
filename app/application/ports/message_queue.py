from collections.abc import Awaitable, Callable
from typing import Protocol


class MessageQueue(Protocol):
    async def enqueue(self, key: str, task: Callable[[], Awaitable[None]]) -> None:
        """Queues an async task for execution. Tasks sharing the same key run in the
        order they were enqueued and never concurrently with each other — this is
        what preserves per-conversation message ordering."""
        ...
