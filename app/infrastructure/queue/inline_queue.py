from collections.abc import Awaitable, Callable


class InlineMessageQueue:
    """Runs the task immediately instead of scheduling it.

    The TwiML reply mode needs the reply *before* the HTTP response is written,
    so the work cannot be deferred. Satisfying the same `MessageQueue` port means
    HandleInboundSms is unchanged between the two modes — the only difference is
    which queue and which SMS provider it was constructed with.

    Per-key ordering is trivially preserved: there is no concurrency to order,
    because the caller awaits completion.
    """

    async def enqueue(self, key: str, task: Callable[[], Awaitable[None]]) -> None:
        await task()
