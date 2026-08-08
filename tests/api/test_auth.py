from app.domain.identity.user import Role
from app.infrastructure.rate_limiter import InMemoryRateLimiter
from app.interface.http import deps
from app.main import app


async def test_login_with_correct_credentials_succeeds(client, wiring):
    await wiring["create_user"].execute("admin@example.com", "s3cret123", Role.ADMIN)

    response = await client.post(
        "/auth/login", json={"email": "admin@example.com", "password": "s3cret123"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "admin"
    assert body["access_token"]


async def test_login_with_bad_credentials_fails(client, wiring):
    response = await client.post(
        "/auth/login", json={"email": "nobody@example.com", "password": "wrong"}
    )
    assert response.status_code == 401


async def test_admin_can_create_user(client, wiring):
    admin = await wiring["create_user"].execute("admin2@example.com", "s3cret123", Role.ADMIN)
    token = wiring["token_service"].issue(admin)

    response = await client.post(
        "/auth/users",
        json={"email": "new-viewer@example.com", "password": "pw123456", "role": "viewer"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 201
    assert response.json()["role"] == "viewer"


async def test_viewer_cannot_create_user(client, wiring):
    viewer = await wiring["create_user"].execute("viewer@example.com", "s3cret123", Role.VIEWER)
    token = wiring["token_service"].issue(viewer)

    response = await client.post(
        "/auth/users",
        json={"email": "other@example.com", "password": "pw123456", "role": "viewer"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


async def test_admin_cannot_create_user_with_weak_password(client, wiring):
    admin = await wiring["create_user"].execute("admin3@example.com", "s3cret123", Role.ADMIN)
    token = wiring["token_service"].issue(admin)

    response = await client.post(
        "/auth/users",
        json={"email": "weak@example.com", "password": "12345678", "role": "viewer"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 422


async def test_login_is_rate_limited_per_client(client, wiring):
    limited = InMemoryRateLimiter(max_per_minute=1)
    app.dependency_overrides[deps.get_login_rate_limiter] = lambda: limited

    first = await client.post(
        "/auth/login", json={"email": "nobody@example.com", "password": "whatever1"}
    )
    second = await client.post(
        "/auth/login", json={"email": "nobody@example.com", "password": "whatever2"}
    )

    assert first.status_code == 401  # rate limiter allowed it through to auth check
    assert second.status_code == 429
