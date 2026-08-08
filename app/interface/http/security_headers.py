from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.infrastructure.observability import increment

_SECURITY_HEADERS = {
    # A05:2021 Security Misconfiguration — hardened defaults for an API service.
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    "Cache-Control": "no-store",
}

# A09:2021 Security Logging and Monitoring Failures — track access-denial
# volume system-wide so a credential-stuffing or scanning campaign shows up
# in /metrics rather than only in raw logs.
_STATUS_COUNTERS = {401: "http_401_total", 403: "http_403_total", 429: "http_429_total"}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adds baseline security response headers and strips the framework's
    Server/identifying headers that would otherwise aid an attacker fingerprinting
    the stack (OWASP A05: Security Misconfiguration)."""

    def __init__(self, app: object, *, hsts: bool) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._hsts = hsts

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in _SECURITY_HEADERS.items():
            response.headers[name] = value

        counter_name = _STATUS_COUNTERS.get(response.status_code)
        if counter_name is not None:
            increment(counter_name)

        if self._hsts:
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains"
            )
        if "Server" in response.headers:
            del response.headers["Server"]
        return response
