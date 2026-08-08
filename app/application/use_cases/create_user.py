from app.application.ports.password_hasher import PasswordHasher
from app.application.ports.user_repository import UserRepository
from app.domain.identity.user import Role, User

# OWASP A07:2021 (Identification and Authentication Failures) — reject weak
# passwords at creation time rather than only relying on hashing strength.
MIN_PASSWORD_LENGTH = 8
_COMMON_PASSWORDS = {
    "password",
    "password1",
    "12345678",
    "123456789",
    "qwertyuiop",
    "changeme123",
    "letmein123",
}
# Note: the dev-mode ADMIN_PASSWORD default ("change-me-please") deliberately
# is NOT in this blocklist — that placeholder is guarded separately in
# Settings._check_secrets, which hard-fails at startup under ENVIRONMENT=production.


class UserAlreadyExistsError(Exception):
    pass


class WeakPasswordError(Exception):
    pass


def _validate_password_strength(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters long"
        )
    if password.lower() in _COMMON_PASSWORDS:
        raise WeakPasswordError("Password is too common — choose a less predictable one")


class CreateUser:
    def __init__(
        self, user_repository: UserRepository, password_hasher: PasswordHasher
    ) -> None:
        self._user_repository = user_repository
        self._password_hasher = password_hasher

    async def execute(self, email: str, password: str, role: Role) -> User:
        _validate_password_strength(password)

        if await self._user_repository.find_by_email(email) is not None:
            raise UserAlreadyExistsError(f"User {email} already exists")

        user = User.create(
            email=email, password_hash=await self._password_hasher.hash(password), role=role
        )
        await self._user_repository.save(user)
        return user
