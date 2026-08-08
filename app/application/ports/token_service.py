from dataclasses import dataclass
from typing import Protocol

from app.domain.identity.user import Role, User


@dataclass(frozen=True, slots=True)
class TokenPayload:
    user_id: str
    email: str
    role: Role


class InvalidTokenError(Exception):
    pass


class TokenService(Protocol):
    def issue(self, user: User) -> str: ...

    def verify(self, token: str) -> TokenPayload:
        """Raises InvalidTokenError if the token is missing, malformed, or expired."""
        ...
