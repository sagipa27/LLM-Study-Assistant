import logging

from app.application.ports.sms_provider import SmsProvider
from app.infrastructure.sms.console_provider import ConsoleSmsProvider
from app.infrastructure.sms.twilio_provider import TwilioSmsProvider
from app.settings import Settings

logger = logging.getLogger(__name__)


def build_sms_provider(settings: Settings) -> SmsProvider:
    credentials = settings.twilio_send_credentials()
    configured = bool(settings.twilio_account_sid and settings.twilio_from_number and credentials)

    if settings.sms_provider == "mock":
        logger.info("SMS_PROVIDER=mock — outbound messages are logged, not sent")
        return ConsoleSmsProvider()

    if settings.sms_provider == "twilio" and not configured:
        # Explicitly asked for Twilio but it can't be built. Failing loudly beats
        # silently logging replies that the operator believes are being sent.
        raise RuntimeError(
            "SMS_PROVIDER=twilio but Twilio is not fully configured — set "
            "TWILIO_ACCOUNT_SID, TWILIO_PHONE_NUMBER and a send credential "
            "(TWILIO_API_KEY_SID/SECRET or TWILIO_AUTH_TOKEN)"
        )

    # Re-tested inline rather than via `configured`, so the type checker can
    # still narrow these away from `str | None`.
    if settings.twilio_account_sid and settings.twilio_from_number and credentials:
        username, password = credentials
        if settings.twilio_api_key_sid:
            logger.info("Twilio sending authenticated with an API key")
        else:
            logger.warning(
                "Twilio sending authenticated with the account Auth Token. Prefer an "
                "API key (TWILIO_API_KEY_SID/SECRET): it can be revoked on its own, "
                "and leaking it does not compromise the whole account."
            )
        return TwilioSmsProvider(
            account_sid=settings.twilio_account_sid,
            auth_username=username,
            auth_password=password,
            from_number=settings.twilio_from_number,
        )

    # Name the specific missing variables. "Not fully configured" alone sends you
    # re-reading docs when the real answer is usually that one value is empty —
    # e.g. .env was overwritten by `cp .env.example .env`.
    missing = [
        name
        for name, value in (
            ("TWILIO_ACCOUNT_SID", settings.twilio_account_sid),
            ("TWILIO_FROM_NUMBER", settings.twilio_from_number),
        )
        if not value
    ]
    if not credentials:
        missing.append("TWILIO_API_KEY_SID+TWILIO_API_KEY_SECRET (or TWILIO_AUTH_TOKEN)")

    logger.warning(
        "Twilio not fully configured — using ConsoleSmsProvider (outbound SMS "
        "logged, not actually sent). Missing/empty: %s",
        ", ".join(missing),
    )
    return ConsoleSmsProvider()
