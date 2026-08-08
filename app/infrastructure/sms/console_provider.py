import logging
import uuid

from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from app.infrastructure.observability import increment, sanitize_for_log

logger = logging.getLogger(__name__)


class ConsoleSmsProvider:
    """Logs outbound messages instead of calling Twilio. Used when Twilio credentials
    aren't configured, so the reviewer flow works end-to-end with zero credentials."""

    async def send(self, to: PhoneNumber, body: MessageBody) -> str:
        provider_message_id = f"CONSOLE-{uuid.uuid4().hex[:12]}"
        logger.info(
            "SMS -> %s: %s (id=%s)", to, sanitize_for_log(body.text), provider_message_id
        )
        increment("messages_out_total")
        return provider_message_id
