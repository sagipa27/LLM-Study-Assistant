from datetime import UTC, datetime, timedelta

import jwt

from app.application.ports.token_service import InvalidTokenError, TokenPayload
from app.domain.identity.user import Role, User


class JwtTokenService:
    def __init__(self, secret: str, algorithm: str, expire_minutes: int) -> None:
        self._secret = secret
        self._algorithm = algorithm
        self._expire_minutes = expire_minutes

    def issue(self, user: User) -> str:
        now = datetime.now(UTC)
        payload = {
            "sub": user.id,
            "email": user.email,
            "role": user.role.value,
            "iat": now,
            "exp": now + timedelta(minutes=self._expire_minutes),
        }
        return jwt.encode(payload, self._secret, algorithm=self._algorithm)

    def verify(self, token: str) -> TokenPayload:
        try:
            payload = jwt.decode(token, self._secret, algorithms=[self._algorithm])
        except jwt.PyJWTError as exc:
            raise InvalidTokenError(str(exc)) from exc

        try:
            return TokenPayload(
                user_id=payload["sub"], email=payload["email"], role=Role(payload["role"])
            )
        except (KeyError, ValueError) as exc:
            raise InvalidTokenError("Malformed token payload") from exc
