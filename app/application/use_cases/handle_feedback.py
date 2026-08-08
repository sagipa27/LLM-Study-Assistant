import logging

from app.application.ports.conversation_repository import ConversationRepository
from app.application.ports.errors import ConcurrencyConflictError
from app.application.use_cases.send_reply import SendReply
from app.domain.conversation.feedback import FeedbackRating
from app.domain.shared.message_body import MessageBody
from app.infrastructure.observability import increment

logger = logging.getLogger(__name__)

ACKNOWLEDGEMENT = "Thanks — noted. Send another question whenever you're ready."


class HandleFeedback:
    """Records a `1`/`0` rating against the reply it refers to.

    Never reaches the model: a rating is not a question, so answering it would
    cost tokens and produce a nonsensical reply. The acknowledgement is fixed
    text, which also tells the student their digit was read as a rating rather
    than as an answer — the one ambiguity in this scheme.
    """

    def __init__(
        self, conversation_repository: ConversationRepository, send_reply: SendReply
    ) -> None:
        self._conversation_repository = conversation_repository
        self._send_reply = send_reply

    async def execute(self, conversation_id: str, rating: FeedbackRating) -> None:
        conversation = await self._conversation_repository.find_by_id(conversation_id)
        if conversation is None:
            raise ValueError(f"No conversation with id {conversation_id}")

        rated = conversation.record_feedback(rating)
        if rated is None:
            # Nothing outstanding to rate; the caller checked before routing
            # here, so this means state changed underneath us.
            logger.info("No rateable reply for %s — ignoring rating", conversation_id)
            return

        increment(
            "feedback_positive_total"
            if rating is FeedbackRating.POSITIVE
            else "feedback_negative_total"
        )
        logger.info(
            "Feedback %s recorded for message %s in %s",
            rating.value,
            rated.id,
            conversation_id,
        )

        message = conversation.record_system_reply(MessageBody(ACKNOWLEDGEMENT))
        try:
            await self._conversation_repository.save(conversation)
        except ConcurrencyConflictError:
            logger.warning("Dropping feedback ack for %s — concurrent write", conversation_id)
            return

        await self._send_reply.execute(conversation_id, message.id)
