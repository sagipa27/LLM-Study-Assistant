"""Twilio signs the PUBLIC url. Behind a tunnel the app sees an internal one, so
without forwarded-header handling every genuine webhook 403s."""

from app.infrastructure.sms.twilio_signature import compute_signature
from app.interface.http import deps
from app.main import app
from app.settings import Settings

AUTH_TOKEN = "real-auth-token"
PUBLIC_URL = "https://abc123.ngrok-free.app/webhooks/sms"
FORM = {
    "From": "+15551234567",
    "To": "+15559999999",
    "Body": "Hello!",
    "MessageSid": "SM-PROXY-1",
}
PROXY_HEADERS = {
    "X-Forwarded-Proto": "https",
    "X-Forwarded-Host": "abc123.ngrok-free.app",
}


async def test_signature_fails_behind_proxy_without_the_setting(client, wiring):
    """Documents the failure mode: signed for the public URL, checked against
    the internal one."""
    app.dependency_overrides[deps.get_settings_dep] = lambda: Settings(
        twilio_auth_token=AUTH_TOKEN, trust_proxy_headers=False
    )
    signature = compute_signature(AUTH_TOKEN, PUBLIC_URL, FORM)

    response = await client.post(
        "/webhooks/sms", data=FORM, headers={**PROXY_HEADERS, "X-Twilio-Signature": signature}
    )

    assert response.status_code == 403


async def test_signature_validates_behind_proxy_with_the_setting(client, wiring):
    app.dependency_overrides[deps.get_settings_dep] = lambda: Settings(
        twilio_auth_token=AUTH_TOKEN, trust_proxy_headers=True
    )
    signature = compute_signature(AUTH_TOKEN, PUBLIC_URL, FORM)

    response = await client.post(
        "/webhooks/sms", data=FORM, headers={**PROXY_HEADERS, "X-Twilio-Signature": signature}
    )

    assert response.status_code == 200


async def test_forged_forwarded_headers_are_ignored_when_untrusted(client, wiring):
    """The security reason the setting defaults to off: with it disabled, an
    attacker cannot choose which URL their signature is checked against."""
    app.dependency_overrides[deps.get_settings_dep] = lambda: Settings(
        twilio_auth_token=AUTH_TOKEN, trust_proxy_headers=False
    )
    attacker_url = "https://attacker.example.com/webhooks/sms"
    signature = compute_signature(AUTH_TOKEN, attacker_url, FORM)

    response = await client.post(
        "/webhooks/sms",
        data=FORM,
        headers={
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "attacker.example.com",
            "X-Twilio-Signature": signature,
        },
    )

    assert response.status_code == 403


async def test_direct_request_still_validates_with_proxy_trust_enabled(client, wiring):
    """Turning the setting on must not break requests that arrive without any
    forwarded headers."""
    app.dependency_overrides[deps.get_settings_dep] = lambda: Settings(
        twilio_auth_token=AUTH_TOKEN, trust_proxy_headers=True
    )
    signature = compute_signature(AUTH_TOKEN, "http://test/webhooks/sms", FORM)

    response = await client.post(
        "/webhooks/sms", data=FORM, headers={"X-Twilio-Signature": signature}
    )

    assert response.status_code == 200
