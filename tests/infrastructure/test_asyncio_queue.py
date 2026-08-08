import asyncio

from app.infrastructure.queue.asyncio_queue import AsyncioMessageQueue


async def test_tasks_with_same_key_run_in_order():
    queue = AsyncioMessageQueue()
    order: list[int] = []

    async def make_task(n: int):
        async def _task() -> None:
            await asyncio.sleep(0.01 if n == 1 else 0)
            order.append(n)

        return _task

    await queue.enqueue("+15551234567", await make_task(1))
    await queue.enqueue("+15551234567", await make_task(2))
    await queue.enqueue("+15551234567", await make_task(3))

    await queue.drain()

    assert order == [1, 2, 3]


async def test_tasks_with_different_keys_do_not_block_each_other():
    queue = AsyncioMessageQueue()
    order: list[str] = []

    async def slow_task() -> None:
        await asyncio.sleep(0.05)
        order.append("slow")

    async def fast_task() -> None:
        order.append("fast")

    await queue.enqueue("+15551111111", slow_task)
    await queue.enqueue("+15552222222", fast_task)

    await queue.drain()

    assert order == ["fast", "slow"]


async def test_exception_in_task_does_not_break_the_queue():
    queue = AsyncioMessageQueue()
    order: list[str] = []

    async def failing_task() -> None:
        raise RuntimeError("boom")

    async def next_task() -> None:
        order.append("ran")

    await queue.enqueue("+15551234567", failing_task)
    await queue.enqueue("+15551234567", next_task)

    await queue.drain()

    assert order == ["ran"]
