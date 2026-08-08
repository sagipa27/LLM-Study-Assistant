"""Spec §5: GET /admin/conversations?phoneNumber=… , admin only."""

from app.domain.identity.user import Role

INBOUND = {
    "From": "+36123456789",
    "To": "+4915888623971",
    "Body": "How do I reset my password?",
    "MessageSid": "SM-ADMIN-1",
}


async def _token(wiring, email: str, role: Role) -> str:
    user = await wiring["create_user"].execute(email, "s3cret123", role)
    return wiring["token_service"].issue(user)


async def test_returns_conversations_for_the_phone_number(client, wiring):
    await client.post("/webhooks/sms", data=INBOUND)
    headers = {"Authorization": f"Bearer {await _token(wiring, 'a@example.com', Role.ADMIN)}"}

    response = await client.get(
        "/admin/conversations", params={"phoneNumber": "+36123456789"}, headers=headers
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["phone_number"] == "+36123456789"

    # The spec asks for incoming messages, generated responses, timestamps and feedback.
    directions = {m["direction"] for m in body[0]["messages"]}
    assert directions == {"inbound", "outbound"}
    for message in body[0]["messages"]:
        assert message["created_at"]
        assert message["feedback"] in {"positive", "negative", "none"}


async def test_unknown_phone_number_returns_an_empty_list(client, wiring):
    headers = {"Authorization": f"Bearer {await _token(wiring, 'b@example.com', Role.ADMIN)}"}

    response = await client.get(
        "/admin/conversations", params={"phoneNumber": "+36999999999"}, headers=headers
    )

    assert response.status_code == 200
    assert response.json() == []


async def test_viewer_is_rejected(client, wiring):
    """Admin-only, unlike /conversations: this looks up a named person's history
    rather than browsing the corpus."""
    headers = {"Authorization": f"Bearer {await _token(wiring, 'v@example.com', Role.VIEWER)}"}

    response = await client.get(
        "/admin/conversations", params={"phoneNumber": "+36123456789"}, headers=headers
    )

    assert response.status_code == 403


async def test_unauthenticated_is_rejected(client, wiring):
    response = await client.get("/admin/conversations", params={"phoneNumber": "+36123456789"})
    assert response.status_code == 401


async def test_malformed_phone_number_is_rejected(client, wiring):
    headers = {"Authorization": f"Bearer {await _token(wiring, 'c@example.com', Role.ADMIN)}"}

    response = await client.get(
        "/admin/conversations", params={"phoneNumber": "36123456789"}, headers=headers
    )

    assert response.status_code == 422


async def test_feedback_is_visible_to_the_admin(client, wiring):
    """The whole point of the endpoint: seeing how answers were rated."""
    await client.post("/webhooks/sms", data=INBOUND)
    await client.post("/webhooks/sms", data={**INBOUND, "Body": "1", "MessageSid": "SM-ADMIN-2"})
    headers = {"Authorization": f"Bearer {await _token(wiring, 'd@example.com', Role.ADMIN)}"}

    response = await client.get(
        "/admin/conversations", params={"phoneNumber": "+36123456789"}, headers=headers
    )

    ratings = [m["feedback"] for m in response.json()[0]["messages"]]
    assert "positive" in ratings
