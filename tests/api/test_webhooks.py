from app.domain.conversation.message import MessageDirection, MessageStatus
from app.domain.shared.phone_number import PhoneNumber
from app.infrastructure.rate_limiter import InMemoryRateLimiter
from app.infrastructure.sms.twilio_signature import compute_signature
from app.interface.http import deps
from app.main import app
from app.settings import Settings

INBOUND_FORM = {
    "From": "+15551234567",
    "To": "+15559999999",
    "Body": "Hello!",
    "MessageSid": "SM1",
}


async def test_inbound_sms_end_to_end_produces_outbound_reply(client, wiring):
    response = await client.post("/webhooks/sms", data=INBOUND_FORM)

    assert response.status_code == 200
    assert "<Response>" in response.text

    conversation = await wiring["conversation_repo"].find_by_phone(PhoneNumber("+15551234567"))
    assert conversation is not None
    outbound = [m for m in conversation.messages if m.direction is MessageDirection.OUTBOUND]
    assert len(outbound) == 1
    assert wiring["sms"].sent


async def test_duplicate_webhook_call_is_idempotent(client, wiring):
    await client.post("/webhooks/sms", data=INBOUND_FORM)
    await client.post("/webhooks/sms", data=INBOUND_FORM)

    conversation = await wiring["conversation_repo"].find_by_phone(PhoneNumber("+15551234567"))
    inbound = [m for m in conversation.messages if m.direction is MessageDirection.INBOUND]
    assert len(inbound) == 1


async def test_status_callback_updates_message(client, wiring):
    await client.post("/webhooks/sms", data=INBOUND_FORM)
    conversation = await wiring["conversation_repo"].find_by_phone(PhoneNumber("+15551234567"))
    outbound = next(m for m in conversation.messages if m.direction is MessageDirection.OUTBOUND)

    response = await client.post(
        "/webhooks/sms/status",
        data={"MessageSid": outbound.provider_message_id, "MessageStatus": "delivered"},
    )

    assert response.status_code == 204
    updated = await wiring["conversation_repo"].find_by_id(conversation.id)
    assert updated.find_message(outbound.id).status is MessageStatus.DELIVERED


async def test_webhook_rejects_invalid_signature_when_auth_token_configured(client, wiring):
    signed_settings = Settings(twilio_auth_token="real-auth-token")
    app.dependency_overrides[deps.get_settings_dep] = lambda: signed_settings

    response = await client.post(
        "/webhooks/sms", data=INBOUND_FORM, headers={"X-Twilio-Signature": "bogus-signature"}
    )

    assert response.status_code == 403


async def test_webhook_accepts_correctly_signed_request(client, wiring):
    auth_token = "real-auth-token"
    signed_settings = Settings(twilio_auth_token=auth_token)
    app.dependency_overrides[deps.get_settings_dep] = lambda: signed_settings

    url = "http://test/webhooks/sms"
    signature = compute_signature(auth_token, url, INBOUND_FORM)

    response = await client.post(
        "/webhooks/sms", data=INBOUND_FORM, headers={"X-Twilio-Signature": signature}
    )

    assert response.status_code == 200


async def test_webhook_returns_429_once_rate_limit_is_exceeded(client, wiring):
    limited_rate_limiter = InMemoryRateLimiter(max_per_minute=1)
    app.dependency_overrides[deps.get_rate_limiter] = lambda: limited_rate_limiter

    first = await client.post("/webhooks/sms", data={**INBOUND_FORM, "MessageSid": "SM-RL-1"})
    second = await client.post("/webhooks/sms", data={**INBOUND_FORM, "MessageSid": "SM-RL-2"})

    assert first.status_code == 200
    assert second.status_code == 429
