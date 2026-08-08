import base64
import hashlib
import hmac
import logging

from app.infrastructure.observability import increment

logger = logging.getLogger(__name__)


def compute_signature(auth_token: str, url: str, params: dict[str, str]) -> str:
    """Twilio's request-signing algorithm: URL + sorted "key+value" concatenated
    params, HMAC-SHA1 with the auth token, base64-encoded."""
    data = url + "".join(f"{key}{value}" for key, value in sorted(params.items()))
    digest = hmac.new(auth_token.encode("utf-8"), data.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("utf-8")


def validate_signature(
    auth_token: str | None, url: str, params: dict[str, str], signature_header: str | None
) -> bool:
    if not auth_token:
        logger.warning(
            "TWILIO_AUTH_TOKEN not set — skipping Twilio signature validation on webhook"
        )
        return True

    if not signature_header:
        increment("invalid_webhook_signature_total")
        return False

    expected = compute_signature(auth_token, url, params)
    valid = hmac.compare_digest(expected, signature_header)
    if not valid:
        increment("invalid_webhook_signature_total")
    return valid
