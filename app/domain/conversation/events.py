from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass(frozen=True, slots=True)
class DomainEvent:
    occurred_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, slots=True)
class InboundMessageReceived(DomainEvent):
    conversation_id: str = ""
    message_id: str = ""
    phone_number: str = ""


@dataclass(frozen=True, slots=True)
class ReplyGenerated(DomainEvent):
    conversation_id: str = ""
    message_id: str = ""


@dataclass(frozen=True, slots=True)
class ReplySent(DomainEvent):
    conversation_id: str = ""
    message_id: str = ""
    provider_message_id: str = ""


@dataclass(frozen=True, slots=True)
class UserOptedOut(DomainEvent):
    conversation_id: str = ""
    phone_number: str = ""


@dataclass(frozen=True, slots=True)
class FeedbackReceived(DomainEvent):
    conversation_id: str = ""
    message_id: str = ""
    rating: str = ""


@dataclass(frozen=True, slots=True)
class UserOptedIn(DomainEvent):
    conversation_id: str = ""
    phone_number: str = ""
