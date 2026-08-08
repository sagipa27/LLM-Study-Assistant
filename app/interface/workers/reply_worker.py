from app.infrastructure.queue.asyncio_queue import AsyncioMessageQueue


class ReplyWorker:
    """Owns the queue's lifecycle. Each inbound message is enqueued as a fully-formed
    task (already bound to GenerateReply/SendReply/HandleOptOut/HandleHelp by
    HandleInboundSms) that runs in the background as soon as it's enqueued — there's
    no separate pull loop to start. On shutdown we drain in-flight tasks so the
    process doesn't exit mid-reply."""

    def __init__(self, message_queue: AsyncioMessageQueue) -> None:
        self._message_queue = message_queue

    async def shutdown(self) -> None:
        await self._message_queue.drain()
