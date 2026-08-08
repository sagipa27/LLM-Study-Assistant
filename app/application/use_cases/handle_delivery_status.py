from app.application.ports.conversation_repository import ConversationRepository

DELIVERED_STATUSES = {"delivered"}
FAILED_STATUSES = {"failed", "undelivered"}


class HandleDeliveryStatus:
    def __init__(self, conversation_repository: ConversationRepository) -> None:
        self._conversation_repository = conversation_repository

    async def execute(self, provider_message_id: str, status: str) -> None:
        conversation = await self._conversation_repository.find_by_provider_message_id(
            provider_message_id
        )
        if conversation is None:
            return  # unknown/untracked message id — nothing to update

        message = next(
            (m for m in conversation.messages if m.provider_message_id == provider_message_id),
            None,
        )
        if message is None:
            return

        normalized = status.lower()
        if normalized in DELIVERED_STATUSES:
            conversation.mark_reply_delivered(message.id)
        elif normalized in FAILED_STATUSES:
            conversation.mark_reply_failed(message.id)
        else:
            return

        await self._conversation_repository.save(conversation)
