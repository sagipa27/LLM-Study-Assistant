from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.application.ports.conversation_repository import ConversationRepository
from app.application.ports.token_service import InvalidTokenError, TokenPayload, TokenService
from app.application.use_cases.authenticate_user import AuthenticateUser
from app.application.use_cases.create_user import CreateUser
from app.application.use_cases.handle_delivery_status import HandleDeliveryStatus
from app.application.use_cases.handle_inbound_sms import HandleInboundSms
from app.domain.identity.user import Role
from app.infrastructure.rate_limiter import InMemoryRateLimiter
from app.infrastructure.sms.collecting_provider import CollectingSmsProvider
from app.settings import Settings

_bearer_scheme = HTTPBearer(auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def get_conversation_repository(request: Request) -> ConversationRepository:
    return request.app.state.conversation_repository  # type: ignore[no-any-return]


def get_handle_inbound_sms(request: Request) -> HandleInboundSms:
    return request.app.state.handle_inbound_sms  # type: ignore[no-any-return]


def get_handle_delivery_status(request: Request) -> HandleDeliveryStatus:
    return request.app.state.handle_delivery_status  # type: ignore[no-any-return]


def get_authenticate_user(request: Request) -> AuthenticateUser:
    return request.app.state.authenticate_user  # type: ignore[no-any-return]


def get_create_user(request: Request) -> CreateUser:
    return request.app.state.create_user  # type: ignore[no-any-return]


def get_token_service(request: Request) -> TokenService:
    return request.app.state.token_service  # type: ignore[no-any-return]


# Builds a HandleInboundSms whose delivery hop captures the reply instead of
# sending it, plus the collector holding it. A factory rather than a singleton:
# the collector is per-request state, so a shared instance would leak one
# student's reply into another's response.
TwimlHandlerFactory = Callable[[], tuple[HandleInboundSms, CollectingSmsProvider]]


def get_rate_limiter(request: Request) -> InMemoryRateLimiter:
    return request.app.state.rate_limiter  # type: ignore[no-any-return]


def get_twiml_handler_factory(request: Request) -> TwimlHandlerFactory:
    return request.app.state.build_twiml_handler  # type: ignore[no-any-return]


def get_login_rate_limiter(request: Request) -> InMemoryRateLimiter:
    return request.app.state.login_rate_limiter  # type: ignore[no-any-return]


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    token_service: TokenService = Depends(get_token_service),
) -> TokenPayload:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        return token_service.verify(credentials.credentials)
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        ) from exc


def require_roles(*allowed: Role) -> Callable[..., Coroutine[Any, Any, TokenPayload]]:
    async def _check(user: TokenPayload = Depends(get_current_user)) -> TokenPayload:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions"
            )
        return user

    return _check
