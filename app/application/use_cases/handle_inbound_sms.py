import logging
from dataclasses import dataclass

from app.application.ports.conversation_repository import ConversationRepository
from app.application.ports.errors import ConcurrencyConflictError, DuplicateMessageError
from app.application.ports.message_queue import MessageQueue
from app.application.use_cases.generate_reply import GenerateReply
from app.application.use_cases.handle_feedback import HandleFeedback
from app.application.use_cases.handle_help import HandleHelp
from app.application.use_cases.handle_opt_in import HandleOptIn
from app.application.use_cases.handle_opt_out import HandleOptOut
from app.domain.conversation.conversation import Conversation
from app.domain.conversation.events import UserOptedIn, UserOptedOut
from app.domain.conversation.status import ConversationStatus
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class HandleInboundSmsResult:
    duplicate: bool
    conversation_id: str
    message_id: str


class HandleInboundSms:
    def __init__(
        self,
        conversation_repository: ConversationRepository,
        message_queue: MessageQueue,
        generate_reply: GenerateReply,
        handle_opt_out: HandleOptOut,
        handle_help: HandleHelp,
        handle_opt_in: HandleOptIn,
        handle_feedback: HandleFeedback,
    ) -> None:
        self._conversation_repository = conversation_repository
        self._message_queue = message_queue
        self._generate_reply = generate_reply
        self._handle_opt_out = handle_opt_out
        self._handle_help = handle_help
        self._handle_opt_in = handle_opt_in
        self._handle_feedback = handle_feedback

    async def execute(
        self, phone_number: PhoneNumber, body: MessageBody, provider_message_id: str
    ) -> HandleInboundSmsResult:
        existing = await self._conversation_repository.find_by_provider_message_id(
            provider_message_id
        )
        if existing is not None:
            duplicate_message = next(
                m for m in existing.messages if m.provider_message_id == provider_message_id
            )
            return HandleInboundSmsResult(
                duplicate=True, conversation_id=existing.id, message_id=duplicate_message.id
            )

        conversation = await self._conversation_repository.find_by_phone(phone_number)
        if conversation is None:
            conversation = Conversation.start(phone_number)

        message = conversation.receive_inbound(body, provider_message_id)
        events = conversation.pop_events()

        try:
            await self._conversation_repository.save(conversation)
        except (DuplicateMessageError, ConcurrencyConflictError):
            # Lost a race with a concurrent delivery of this same webhook (providers
            # retry, and retries can overlap) or with another message on this
            # conversation. The check-then-insert above is inherently racy; the
            # unique index is the real guard, and landing here means the other
            # writer already persisted this MessageSid. Treat as a duplicate —
            # replying twice to one inbound SMS is worse than replying once.
            logger.info(
                "Concurrent write for MessageSid=%s — treating as duplicate",
                provider_message_id,
            )
            return HandleInboundSmsResult(
                duplicate=True, conversation_id=conversation.id, message_id=message.id
            )

        opted_out_now = any(isinstance(event, UserOptedOut) for event in events)
        opted_in_now = any(isinstance(event, UserOptedIn) for event in events)
        already_opted_out = conversation.status is ConversationStatus.OPTED_OUT
        conversation_id = conversation.id

        # Decide feedback BEFORE saving: rateable_reply() depends on the reply
        # being the message before this one, which stays true here.
        rating = body.feedback_rating
        is_feedback = rating is not None and conversation.rateable_reply() is not None

        if opted_out_now:
            await self._message_queue.enqueue(
                str(phone_number), lambda: self._handle_opt_out.execute(conversation_id)
            )
        elif opted_in_now:
            await self._message_queue.enqueue(
                str(phone_number), lambda: self._handle_opt_in.execute(conversation_id)
            )
        elif is_feedback and rating is not None:
            await self._message_queue.enqueue(
                str(phone_number), lambda: self._handle_feedback.execute(conversation_id, rating)
            )
        elif body.is_help_keyword:
            await self._message_queue.enqueue(
                str(phone_number), lambda: self._handle_help.execute(conversation_id)
            )
        elif not already_opted_out:
            await self._message_queue.enqueue(
                str(phone_number), lambda: self._generate_reply.execute(conversation_id)
            )
        # else: already opted out and not a STOP/HELP keyword — record only, no reply.

        return HandleInboundSmsResult(
            duplicate=False, conversation_id=conversation_id, message_id=message.id
        )
