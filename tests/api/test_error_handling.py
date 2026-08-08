from httpx import ASGITransport, AsyncClient

from app.domain.identity.user import Role
from app.interface.http import deps
from app.main import app


class _BrokenConversationRepository:
    async def list_conversations(self, limit: int = 50, offset: int = 0):
        raise RuntimeError("leaked: database password is hunter2")


async def test_unhandled_exception_returns_generic_500_without_details(wiring):
    admin = await wiring["create_user"].execute("admin@example.com", "s3cret123", Role.ADMIN)
    token = wiring["token_service"].issue(admin)
    app.dependency_overrides[deps.get_conversation_repository] = _BrokenConversationRepository

    # raise_app_exceptions=False: inspect the actual HTTP response Starlette's
    # ServerErrorMiddleware sends, matching what a real client behind uvicorn sees,
    # rather than having httpx re-raise the in-process exception (its default).
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as broken_client:
        response = await broken_client.get(
            "/conversations", headers={"Authorization": f"Bearer {token}"}
        )

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "hunter2" not in response.text
    assert "RuntimeError" not in response.text
    assert "Traceback" not in response.text
