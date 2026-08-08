from fastapi import APIRouter, Depends

from app.application.ports.token_service import TokenPayload
from app.domain.identity.user import Role
from app.infrastructure.observability import snapshot
from app.interface.http.deps import require_roles

router = APIRouter(tags=["metrics"])


@router.get("/metrics")
async def get_metrics(
    _admin: TokenPayload = Depends(require_roles(Role.ADMIN)),
) -> dict[str, float]:
    """In-process counters (messages in/out, LLM latency, failures, and the
    security counters in docs/SECURITY.md's A09 section).

    Admin-gated: these numbers are operational intelligence. Message volumes and
    failed-login counts tell an attacker whether their credential-stuffing run is
    landing and how much traffic the service handles — that shouldn't be public.
    A scrape-only service account (role=admin) is the intended consumer.
    """
    return snapshot()
