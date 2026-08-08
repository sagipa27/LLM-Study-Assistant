import asyncio

import bcrypt

_MAX_BCRYPT_BYTES = 72


class BcryptPasswordHasher:
    """bcrypt at the default cost (12 rounds) takes ~200ms of pure CPU. Running
    that inline in an async handler stalls the whole event loop for that long —
    no other request, webhook, or worker task makes progress — and gives an
    attacker a cheap amplification lever on the login endpoint. asyncio.to_thread
    moves it to the default executor so only that one request waits.
    """

    async def hash(self, plain: str) -> str:
        return await asyncio.to_thread(self._hash_sync, plain)

    async def verify(self, plain: str, hashed: str) -> bool:
        return await asyncio.to_thread(self._verify_sync, plain, hashed)

    def _hash_sync(self, plain: str) -> str:
        return bcrypt.hashpw(self._truncate(plain), bcrypt.gensalt()).decode("utf-8")

    def _verify_sync(self, plain: str, hashed: str) -> bool:
        return bcrypt.checkpw(self._truncate(plain), hashed.encode("utf-8"))

    @staticmethod
    def _truncate(plain: str) -> bytes:
        return plain.encode("utf-8")[:_MAX_BCRYPT_BYTES]
