from dataclasses import dataclass

from app.application.ports.password_hasher import PasswordHasher
from app.application.ports.token_service import TokenService
from app.application.ports.user_repository import UserRepository


class InvalidCredentialsError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class AuthResult:
    token: str
    role: str


class AuthenticateUser:
    def __init__(
        self,
        user_repository: UserRepository,
        token_service: TokenService,
        password_hasher: PasswordHasher,
    ) -> None:
        self._user_repository = user_repository
        self._token_service = token_service
        self._password_hasher = password_hasher

    async def execute(self, email: str, password: str) -> AuthResult:
        user = await self._user_repository.find_by_email(email)
        if user is None or not await self._password_hasher.verify(password, user.password_hash):
            raise InvalidCredentialsError("Invalid email or password")

        token = self._token_service.issue(user)
        return AuthResult(token=token, role=user.role.value)
