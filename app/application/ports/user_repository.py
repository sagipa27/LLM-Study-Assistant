from typing import Protocol

from app.domain.identity.user import User


class UserRepository(Protocol):
    async def find_by_email(self, email: str) -> User | None: ...

    async def save(self, user: User) -> None: ...

    async def any_exists(self) -> bool: ...
