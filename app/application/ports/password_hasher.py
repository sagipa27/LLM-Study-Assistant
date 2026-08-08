from typing import Protocol


class PasswordHasher(Protocol):
    """Kept as its own port so the application layer never imports passlib/bcrypt
    directly.

    Async by design: a correctly-configured password hash is deliberately slow
    (~200ms), which is long enough to stall an event loop and block every other
    in-flight request. Implementations are expected to move that work off the
    loop rather than doing it inline.
    """

    async def hash(self, plain: str) -> str: ...

    async def verify(self, plain: str, hashed: str) -> bool: ...
