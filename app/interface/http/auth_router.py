import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.application.ports.token_service import TokenPayload
from app.application.use_cases.authenticate_user import AuthenticateUser, InvalidCredentialsError
from app.application.use_cases.create_user import (
    CreateUser,
    UserAlreadyExistsError,
    WeakPasswordError,
)
from app.domain.identity.user import Role
from app.infrastructure.observability import increment, sanitize_for_log
from app.infrastructure.rate_limiter import InMemoryRateLimiter
from app.interface.http.deps import (
    get_authenticate_user,
    get_create_user,
    get_login_rate_limiter,
    require_roles,
)
from app.interface.http.schemas import (
    CreateUserRequest,
    LoginRequest,
    LoginResponse,
    UserResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=LoginResponse)
async def login(
    request: Request,
    payload: LoginRequest,
    authenticate_user: AuthenticateUser = Depends(get_authenticate_user),
    login_rate_limiter: InMemoryRateLimiter = Depends(get_login_rate_limiter),
) -> LoginResponse:
    # OWASP A07:2021 — throttle by client IP to slow down credential stuffing /
    # brute force, independent of which account is being targeted.
    client_ip = _client_ip(request)
    if not login_rate_limiter.allow(client_ip):
        increment("login_rate_limited_total")
        logger.warning("Login rate limit exceeded for client=%s", client_ip)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts, try again shortly",
        )

    try:
        result = await authenticate_user.execute(payload.email, payload.password)
    except InvalidCredentialsError as exc:
        increment("failed_logins_total")
        logger.warning(
            "Failed login attempt for email=%s client=%s",
            sanitize_for_log(payload.email),
            client_ip,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password"
        ) from exc
    return LoginResponse(access_token=result.token, role=result.role)


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user_endpoint(
    payload: CreateUserRequest,
    create_user: CreateUser = Depends(get_create_user),
    _admin: TokenPayload = Depends(require_roles(Role.ADMIN)),
) -> UserResponse:
    try:
        user = await create_user.execute(payload.email, payload.password, Role(payload.role))
    except UserAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except WeakPasswordError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return UserResponse.from_domain(user)
