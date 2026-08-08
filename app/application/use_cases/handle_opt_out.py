from app.application.ports.conversation_repository import ConversationRepository
from app.application.use_cases.send_reply import SendReply
from app.domain.shared.message_body import MessageBody

OPT_OUT_CONFIRMATION_TEXT = (
    "You have been unsubscribed and will not receive further messages. "
    "Reply START to resubscribe."
)


class HandleOptOut:
    def __init__(
        self, conversation_repository: ConversationRepository, send_reply: SendReply
    ) -> None:
        self._conversation_repository = conversation_repository
        self._send_reply = send_reply

    async def execute(self, conversation_id: str) -> None:
        conversation = await self._conversation_repository.find_by_id(conversation_id)
        if conversation is None:
            raise ValueError(f"No conversation with id {conversation_id}")

        message = conversation.record_system_reply(MessageBody(OPT_OUT_CONFIRMATION_TEXT))
        await self._conversation_repository.save(conversation)

        await self._send_reply.execute(conversation_id, message.id)
