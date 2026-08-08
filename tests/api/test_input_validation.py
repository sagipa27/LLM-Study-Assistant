from app.domain.identity.user import Role


async def test_login_rejects_malformed_email(client, wiring):
    response = await client.post(
        "/auth/login", json={"email": "not-an-email", "password": "whatever1"}
    )
    assert response.status_code == 422


async def test_login_rejects_oversized_password(client, wiring):
    response = await client.post(
        "/auth/login", json={"email": "user@example.com", "password": "x" * 500}
    )
    assert response.status_code == 422


async def test_create_user_rejects_malformed_email(client, wiring):
    admin = await wiring["create_user"].execute("admin@example.com", "s3cret123", Role.ADMIN)
    token = wiring["token_service"].issue(admin)

    response = await client.post(
        "/auth/users",
        json={"email": "not-an-email", "password": "pw123456", "role": "viewer"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 422
