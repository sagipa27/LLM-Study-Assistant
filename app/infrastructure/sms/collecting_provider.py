import uuid

from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber


class CollectingSmsProvider:
    """Captures the outbound reply instead of sending it.

    Used by the TwiML reply mode, where Twilio delivers the message itself from
    the webhook response rather than us calling the REST API. Because delivery
    is just another `SmsProvider`, the entire pipeline — dedupe, opt-out, HELP,
    moderation, the LLM call — is reused unchanged; only the final hop differs.

    One instance per request: it holds the captured text, so sharing it across
    concurrent webhooks would leak one student's reply into another's response.
    """

    def __init__(self) -> None:
        self.captured: list[str] = []

    async def send(self, to: PhoneNumber, body: MessageBody) -> str:
        self.captured.append(body.text)
        # Must be globally unique, not per-instance: provider_message_id has a
        # unique index, and a fresh collector per request means a counter would
        # restart at 1 every time and collide on the second message.
        return f"TWIML-{uuid.uuid4().hex[:12]}"

    @property
    def reply(self) -> str | None:
        return "\n\n".join(self.captured) if self.captured else None
