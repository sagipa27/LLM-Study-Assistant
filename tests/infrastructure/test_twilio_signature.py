from app.infrastructure.sms.twilio_signature import compute_signature, validate_signature


def test_validate_signature_accepts_correctly_signed_request():
    auth_token = "test-auth-token"
    url = "https://example.com/webhooks/sms"
    params = {"From": "+15551234567", "Body": "Hello", "MessageSid": "SM123"}
    signature = compute_signature(auth_token, url, params)

    assert validate_signature(auth_token, url, params, signature)


def test_validate_signature_rejects_tampered_params():
    auth_token = "test-auth-token"
    url = "https://example.com/webhooks/sms"
    params = {"From": "+15551234567", "Body": "Hello", "MessageSid": "SM123"}
    signature = compute_signature(auth_token, url, params)

    tampered = dict(params, Body="Goodbye")
    assert not validate_signature(auth_token, url, tampered, signature)


def test_validate_signature_rejects_missing_header():
    assert not validate_signature("test-auth-token", "https://example.com", {}, None)


def test_validate_signature_skips_when_no_auth_token_configured():
    assert validate_signature(None, "https://example.com", {}, None)
