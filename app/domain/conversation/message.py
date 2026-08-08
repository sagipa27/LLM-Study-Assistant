import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from app.domain.conversation.feedback import FeedbackRating
from app.domain.shared.message_body import MessageBody


class MessageDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class MessageStatus(StrEnum):
    RECEIVED = "received"
    QUEUED = "queued"
    PROCESSING = "processing"
    SENT = "sent"
    DELIVERED = "delivered"
    FAILED = "failed"


@dataclass(slots=True)
class Message:
    id: str
    direction: MessageDirection
    body: MessageBody
    status: MessageStatus
    provider_message_id: str | None = None
    llm_model: str | None = None
    llm_tokens: int | None = None
    # Set on OUTBOUND messages only: the student's rating of this reply.
    feedback: FeedbackRating | None = None
    # Service message (opt-out confirmation, HELP, moderation refusal, feedback
    # acknowledgement) rather than a tutor answer. Not rateable: a student
    # rating "Thanks — noted" tells us nothing about answer quality.
    is_system: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def inbound(cls, body: MessageBody, provider_message_id: str) -> "Message":
        return cls(
            id=str(uuid.uuid4()),
            direction=MessageDirection.INBOUND,
            body=body,
            status=MessageStatus.RECEIVED,
            provider_message_id=provider_message_id,
        )

    @classmethod
    def outbound_pending(cls, body: MessageBody) -> "Message":
        return cls(
            id=str(uuid.uuid4()),
            direction=MessageDirection.OUTBOUND,
            body=body,
            status=MessageStatus.QUEUED,
        )

    def attach_llm_metadata(self, model: str, tokens: int) -> None:
        self.llm_model = model
        self.llm_tokens = tokens

    def mark_processing(self) -> None:
        self.status = MessageStatus.PROCESSING

    def mark_sent(self, provider_message_id: str) -> None:
        self.status = MessageStatus.SENT
        self.provider_message_id = provider_message_id

    def mark_delivered(self) -> None:
        self.status = MessageStatus.DELIVERED

    def mark_failed(self) -> None:
        self.status = MessageStatus.FAILED
