import uuid
from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    VIEWER = "viewer"


@dataclass(slots=True)
class User:
    """An account holder for the JWT-protected API. Auth is a supporting subdomain,
    kept separate from the Conversation aggregate."""

    id: str
    email: str
    password_hash: str
    role: Role

    def __post_init__(self) -> None:
        if "@" not in self.email:
            raise ValueError(f"Invalid email: {self.email!r}")

    @classmethod
    def create(cls, email: str, password_hash: str, role: Role) -> "User":
        return cls(id=str(uuid.uuid4()), email=email, password_hash=password_hash, role=role)

    @property
    def is_admin(self) -> bool:
        return self.role is Role.ADMIN
