import logging

from app.application.ports.conversation_repository import ConversationRepository
from app.application.ports.errors import ConcurrencyConflictError
from app.application.ports.sms_provider import SmsProvider

logger = logging.getLogger(__name__)

_MAX_SAVE_ATTEMPTS = 3


class SendReply:
    def __init__(
        self, conversation_repository: ConversationRepository, sms_provider: SmsProvider
    ) -> None:
        self._conversation_repository = conversation_repository
        self._sms_provider = sms_provider

    async def execute(self, conversation_id: str, message_id: str) -> None:
        conversation = await self._conversation_repository.find_by_id(conversation_id)
        if conversation is None:
            raise ValueError(f"No conversation with id {conversation_id}")

        message = conversation.find_message(message_id)
        if message is None:
            raise ValueError(f"No message {message_id} in conversation {conversation_id}")

        provider_message_id = await self._sms_provider.send(
            conversation.phone_number, message.body
        )

        # The SMS is already out the door — unlike GenerateReply, we can't just drop
        # this on conflict. Losing the write would leave the message stuck in
        # "queued" and orphan its delivery-status callback (which matches on
        # provider_message_id). Re-load and re-apply until it sticks.
        for attempt in range(_MAX_SAVE_ATTEMPTS):
            try:
                conversation.mark_reply_sent(message_id, provider_message_id)
                await self._conversation_repository.save(conversation)
                return
            except ConcurrencyConflictError:
                if attempt == _MAX_SAVE_ATTEMPTS - 1:
                    logger.error(
                        "Could not record send status for message %s after %d attempts "
                        "(SMS was sent, provider_message_id=%s)",
                        message_id,
                        _MAX_SAVE_ATTEMPTS,
                        provider_message_id,
                    )
                    raise
                reloaded = await self._conversation_repository.find_by_id(conversation_id)
                if reloaded is None:
                    return
                conversation = reloaded
