import asyncio
import time

from app.infrastructure.auth.password_hasher import BcryptPasswordHasher


async def test_hash_and_verify_round_trip():
    hasher = BcryptPasswordHasher()
    hashed = await hasher.hash("s3cret-password")

    assert hashed != "s3cret-password"
    assert await hasher.verify("s3cret-password", hashed)
    assert not await hasher.verify("wrong-password", hashed)


async def test_hashing_does_not_block_the_event_loop():
    """bcrypt is ~200ms of CPU. If it ran inline, this concurrent heartbeat would
    be starved and its ticks would stall; off the loop, it keeps ticking."""
    hasher = BcryptPasswordHasher()
    ticks = 0
    stop = False

    async def heartbeat() -> None:
        nonlocal ticks
        while not stop:
            ticks += 1
            await asyncio.sleep(0.001)

    beat = asyncio.create_task(heartbeat())
    start = time.perf_counter()
    await hasher.hash("some-password-to-hash")
    elapsed = time.perf_counter() - start
    stop = True
    await beat

    # The hash must actually have been slow enough to be meaningful, and the loop
    # must have stayed responsive throughout it.
    assert elapsed > 0.02, "bcrypt cost is suspiciously low — is it configured?"
    assert ticks > 5, f"event loop was starved during hashing (only {ticks} ticks)"
