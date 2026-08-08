from dataclasses import dataclass
from typing import Protocol

from app.domain.conversation.conversation import Conversation
from app.domain.conversation.message import Message
from app.domain.shared.phone_number import PhoneNumber


@dataclass(frozen=True, slots=True)
class ConversationSummary:
    """Read model for listing conversations. Exists so the list endpoint can be
    served by a single aggregate query instead of hydrating every conversation's
    full message history just to report a count."""

    id: str
    phone_number: str
    status: str
    message_count: int


class ConversationRepository(Protocol):
    async def find_by_phone(self, phone_number: PhoneNumber) -> Conversation | None: ...

    async def find_by_id(self, conversation_id: str) -> Conversation | None: ...

    async def find_by_provider_message_id(self, provider_message_id: str) -> Conversation | None:
        """Looks up a conversation by any message's provider_message_id (inbound
        MessageSid for dedup, or outbound MessageSid for delivery-status callbacks)."""
        ...

    async def save(self, conversation: Conversation) -> None:
        """Persists the aggregate. Raises ConcurrencyConflictError if it was modified
        since it was loaded, or DuplicateMessageError if a unique constraint
        (provider_message_id / phone_number) was violated by a concurrent write."""
        ...

    async def list_summaries(
        self, limit: int = 50, offset: int = 0
    ) -> list[ConversationSummary]: ...

    async def count_messages(self, conversation_id: str) -> int: ...

    async def list_messages(
        self, conversation_id: str, limit: int = 50, offset: int = 0
    ) -> list[Message]: ...
