from typing import Protocol

from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber


class SmsProvider(Protocol):
    async def send(self, to: PhoneNumber, body: MessageBody) -> str:
        """Sends an SMS and returns the provider's message id."""
        ...
