import base64
import logging

import httpx
import pytest

from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from app.infrastructure.sms.console_provider import ConsoleSmsProvider
from app.infrastructure.sms.factory import build_sms_provider
from app.infrastructure.sms.twilio_provider import TwilioSmsProvider
from app.settings import Settings

ACCOUNT_SID = "AC" + "0" * 32
API_KEY_SID = "SK" + "1" * 32


def _settings(**overrides) -> Settings:
    base = {
        "_env_file": None,
        "twilio_account_sid": ACCOUNT_SID,
        "twilio_from_number": "+15551234567",
    }
    return Settings(**{**base, **overrides})  # type: ignore[arg-type]


def test_api_key_is_preferred_over_auth_token():
    settings = _settings(
        twilio_api_key_sid=API_KEY_SID,
        twilio_api_key_secret="key-secret",
        twilio_auth_token="account-auth-token",
    )
    assert settings.twilio_send_credentials() == (API_KEY_SID, "key-secret")


def test_falls_back_to_auth_token_when_no_api_key():
    settings = _settings(twilio_auth_token="account-auth-token")
    assert settings.twilio_send_credentials() == (ACCOUNT_SID, "account-auth-token")


def test_no_credentials_when_api_key_is_only_half_configured():
    """A key SID without its secret is a misconfiguration, not a partial credential."""
    settings = _settings(twilio_api_key_sid=API_KEY_SID)
    assert settings.twilio_send_credentials() is None


def test_factory_returns_console_provider_without_credentials():
    assert isinstance(build_sms_provider(_settings()), ConsoleSmsProvider)


def test_factory_returns_twilio_provider_with_api_key():
    settings = _settings(twilio_api_key_sid=API_KEY_SID, twilio_api_key_secret="s")
    assert isinstance(build_sms_provider(settings), TwilioSmsProvider)


async def test_api_key_is_sent_as_basic_auth_and_account_sid_stays_in_the_path():
    """The API key authenticates the call, but the URL is still scoped to the
    account — swapping credentials must not change which account is targeted."""
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={"sid": "SM123"})

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), auth=(API_KEY_SID, "key-secret")
    )
    provider = TwilioSmsProvider(
        account_sid=ACCOUNT_SID,
        auth_username=API_KEY_SID,
        auth_password="key-secret",
        from_number="+15551234567",
        http_client=client,
    )

    sid = await provider.send(PhoneNumber("+15559999999"), MessageBody("hi"))

    assert sid == "SM123"
    assert ACCOUNT_SID in seen["url"]
    assert API_KEY_SID not in seen["url"]

    decoded = base64.b64decode(seen["auth"].split(" ", 1)[1]).decode()
    assert decoded == f"{API_KEY_SID}:key-secret"


async def test_twilio_error_body_is_surfaced_in_the_log(caplog):
    """A bare '422 Unprocessable Entity' is undiagnosable; the Twilio error code
    in the body is what tells you it's an unverified trial number."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            422,
            json={
                "code": 21608,
                "message": "The number +15551234567 is unverified. Trial accounts "
                "may only send messages to verified numbers.",
            },
        )

    provider = TwilioSmsProvider(
        account_sid=ACCOUNT_SID,
        auth_username=API_KEY_SID,
        auth_password="s",
        from_number="+15551234567",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    with caplog.at_level(logging.ERROR), pytest.raises(httpx.HTTPStatusError):
        await provider.send(PhoneNumber("+15559999999"), MessageBody("hi"))

    logged = caplog.text
    assert "21608" in logged
    assert "unverified" in logged
    assert "twilio.com/docs/errors/21608" in logged


def test_missing_twilio_variables_are_named_in_the_warning(caplog):
    """'Not fully configured' on its own sends you re-reading docs; the specific
    empty variable is the actionable part."""
    with caplog.at_level(logging.WARNING):
        build_sms_provider(Settings(_env_file=None))  # type: ignore[arg-type]

    assert "TWILIO_ACCOUNT_SID" in caplog.text
    assert "TWILIO_FROM_NUMBER" in caplog.text
    assert "TWILIO_API_KEY_SID" in caplog.text


def test_only_the_actually_missing_variable_is_named(caplog):
    settings = _settings(twilio_api_key_sid=API_KEY_SID, twilio_api_key_secret="s")
    settings.twilio_from_number = None

    with caplog.at_level(logging.WARNING):
        build_sms_provider(settings)

    assert "TWILIO_FROM_NUMBER" in caplog.text
    assert "TWILIO_ACCOUNT_SID" not in caplog.text


def test_from_number_without_leading_plus_is_rejected_at_startup():
    """Twilio answers a non-E.164 From with 21606 ('not a valid, SMS-capable
    number'), which points at the console rather than at the missing '+'."""
    with pytest.raises(ValueError, match="E.164"):
        Settings(_env_file=None, twilio_from_number="4915888623971")  # type: ignore[arg-type]


def test_valid_e164_from_number_is_accepted():
    settings = Settings(_env_file=None, twilio_from_number="+4915888623971")  # type: ignore[arg-type]
    assert settings.twilio_from_number == "+4915888623971"
