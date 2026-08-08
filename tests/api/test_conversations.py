from app.domain.identity.user import Role


async def test_unauthenticated_request_is_rejected(client):
    response = await client.get("/conversations")
    assert response.status_code == 401


async def test_viewer_can_list_conversations(client, wiring):
    viewer = await wiring["create_user"].execute("viewer@example.com", "s3cret123", Role.VIEWER)
    token = wiring["token_service"].issue(viewer)

    response = await client.get("/conversations", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json() == []


async def test_get_conversation_messages_not_found(client, wiring):
    admin = await wiring["create_user"].execute("admin@example.com", "s3cret123", Role.ADMIN)
    token = wiring["token_service"].issue(admin)

    response = await client.get(
        "/conversations/does-not-exist/messages", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 404


async def test_invalid_token_is_rejected(client):
    response = await client.get(
        "/conversations", headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert response.status_code == 401
