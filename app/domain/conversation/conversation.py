import uuid
from dataclasses import dataclass, field

from app.domain.conversation.events import (
    DomainEvent,
    FeedbackReceived,
    InboundMessageReceived,
    ReplyGenerated,
    ReplySent,
    UserOptedIn,
    UserOptedOut,
)
from app.domain.conversation.feedback import FeedbackRating
from app.domain.conversation.message import Message, MessageDirection, MessageStatus
from app.domain.conversation.status import ConversationStatus
from app.domain.shared.exceptions import ConversationOptedOutError
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber


@dataclass(slots=True)
class Conversation:
    """Aggregate root: a chat thread with a single user phone number."""

    id: str
    phone_number: PhoneNumber
    service_number: PhoneNumber | None = None
    status: ConversationStatus = ConversationStatus.ACTIVE
    messages: list[Message] = field(default_factory=list)
    # Optimistic-locking token: the version this instance was loaded at. The
    # repository refuses to persist a mutation whose base version is no longer
    # current, which is what stops a slow LLM reply from overwriting a STOP that
    # landed while it was generating.
    version: int = 0
    _events: list[DomainEvent] = field(default_factory=list)

    @classmethod
    def start(
        cls, phone_number: PhoneNumber, service_number: PhoneNumber | None = None
    ) -> "Conversation":
        return cls(id=str(uuid.uuid4()), phone_number=phone_number, service_number=service_number)

    def pop_events(self) -> list[DomainEvent]:
        events, self._events = self._events, []
        return events

    def find_message(self, message_id: str) -> Message | None:
        return next((m for m in self.messages if m.id == message_id), None)

    def receive_inbound(self, body: MessageBody, provider_message_id: str) -> Message:
        message = Message.inbound(body, provider_message_id)
        self.messages.append(message)
        self._events.append(
            InboundMessageReceived(
                conversation_id=self.id,
                message_id=message.id,
                phone_number=str(self.phone_number),
            )
        )
        if body.is_stop_keyword:
            self.opt_out()
        elif body.is_start_keyword:
            self.opt_in()
        return message

    def opt_out(self) -> None:
        if self.status is ConversationStatus.OPTED_OUT:
            return
        self.status = ConversationStatus.OPTED_OUT
        self._events.append(
            UserOptedOut(conversation_id=self.id, phone_number=str(self.phone_number))
        )

    def opt_in(self) -> None:
        """Re-subscribes after a STOP. The opt-out confirmation tells the user to
        reply START, so this has to be reachable — an opt-out you cannot reverse
        is both a broken promise and a compliance problem."""
        if self.status is ConversationStatus.ACTIVE:
            return
        self.status = ConversationStatus.ACTIVE
        self._events.append(
            UserOptedIn(conversation_id=self.id, phone_number=str(self.phone_number))
        )

    def rateable_reply(self) -> Message | None:
        """The reply a bare `1`/`0` would be rating, if any.

        Deliberately narrow, because `1` is also a perfectly good answer to a
        maths question. It counts as a rating only when it directly follows an
        unrated reply — nothing else in between. If the student has since sent
        another message, or already rated that reply, a digit is just content.
        """
        last_outbound = next(
            (
                index
                for index in reversed(range(len(self.messages)))
                if self.messages[index].direction is MessageDirection.OUTBOUND
                and not self.messages[index].is_system
            ),
            None,
        )
        if last_outbound is None:
            return None

        # At most one message may follow the reply: the rating itself.
        if len(self.messages) - last_outbound > 2:
            return None

        target = self.messages[last_outbound]
        return target if target.feedback is None else None

    def record_feedback(self, rating: FeedbackRating) -> Message | None:
        """Attaches a rating to the reply it refers to. Returns that reply, or
        None if there was nothing outstanding to rate."""
        target = self.rateable_reply()
        if target is None:
            return None
        target.feedback = rating
        self._events.append(
            FeedbackReceived(
                conversation_id=self.id,
                message_id=target.id,
                rating=rating.value,
            )
        )
        return target

    def record_outbound_reply(self, body: MessageBody) -> Message:
        if self.status is ConversationStatus.OPTED_OUT:
            raise ConversationOptedOutError(
                f"Cannot send a reply to opted-out conversation {self.id}"
            )
        message = Message.outbound_pending(body)
        self.messages.append(message)
        self._events.append(ReplyGenerated(conversation_id=self.id, message_id=message.id))
        return message

    def record_system_reply(self, body: MessageBody) -> Message:
        """Compliance/system replies (opt-out confirmation, HELP info) bypass the
        opted-out invariant — unlike LLM-generated replies, they must go out even
        after the user has opted out."""
        message = Message.outbound_pending(body)
        message.is_system = True
        self.messages.append(message)
        return message

    def mark_reply_sent(self, message_id: str, provider_message_id: str) -> None:
        message = self.find_message(message_id)
        if message is None:
            raise ValueError(f"No message {message_id} in conversation {self.id}")
        message.mark_sent(provider_message_id)
        self._events.append(
            ReplySent(
                conversation_id=self.id,
                message_id=message_id,
                provider_message_id=provider_message_id,
            )
        )

    def mark_reply_delivered(self, message_id: str) -> None:
        message = self.find_message(message_id)
        if message is None:
            raise ValueError(f"No message {message_id} in conversation {self.id}")
        message.mark_delivered()

    def mark_reply_failed(self, message_id: str) -> None:
        message = self.find_message(message_id)
        if message is None:
            raise ValueError(f"No message {message_id} in conversation {self.id}")
        message.mark_failed()

    def recent_history(self, limit: int) -> list[Message]:
        return self.messages[-limit:] if limit > 0 else []

    @property
    def has_pending_outbound(self) -> bool:
        return any(
            m.status in (MessageStatus.QUEUED, MessageStatus.PROCESSING) for m in self.messages
        )
