from app.domain.identity.user import Role
from app.interface.http import deps
from app.main import app
from app.settings import Settings


async def _admin_headers(wiring, email: str = "admin@example.com") -> dict[str, str]:
    admin = await wiring["create_user"].execute(email, "s3cret123", Role.ADMIN)
    return {"Authorization": f"Bearer {wiring['token_service'].issue(admin)}"}


async def test_401_and_403_are_counted_in_metrics(client, wiring):
    headers = await _admin_headers(wiring)
    viewer = await wiring["create_user"].execute("viewer@example.com", "s3cret123", Role.VIEWER)
    token = wiring["token_service"].issue(viewer)

    await client.get("/conversations")  # 401
    await client.post(
        "/auth/users",
        json={"email": "x@example.com", "password": "pw123456", "role": "viewer"},
        headers={"Authorization": f"Bearer {token}"},
    )  # 403

    response = await client.get("/metrics", headers=headers)
    body = response.json()
    assert body["http_401_total"] >= 1
    assert body["http_403_total"] >= 1


async def test_invalid_webhook_signature_is_counted(client, wiring):
    headers = await _admin_headers(wiring)
    signed_settings = Settings(twilio_auth_token="real-auth-token")
    app.dependency_overrides[deps.get_settings_dep] = lambda: signed_settings

    await client.post(
        "/webhooks/sms",
        data={
            "From": "+15551234567",
            "To": "+15559999999",
            "Body": "Hello!",
            "MessageSid": "SM-SIG-1",
        },
        headers={"X-Twilio-Signature": "bogus"},
    )

    response = await client.get("/metrics", headers=headers)
    assert response.json()["invalid_webhook_signature_total"] >= 1
