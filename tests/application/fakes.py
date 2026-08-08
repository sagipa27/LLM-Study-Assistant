import copy
import uuid
from collections.abc import Awaitable, Callable

from app.application.ports.conversation_repository import ConversationSummary
from app.application.ports.errors import ConcurrencyConflictError, DuplicateMessageError
from app.application.ports.llm_client import Completion, PromptMessage
from app.application.ports.token_service import InvalidTokenError, TokenPayload
from app.domain.conversation.conversation import Conversation
from app.domain.conversation.message import Message
from app.domain.identity.user import User
from app.domain.moderation.decision import ModerationDecision
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber


class FakeConversationRepository:
    """In-memory stand-in for the SQLAlchemy repository.

    Deliberately copies on both read and write, and enforces the same optimistic
    -locking and unique-constraint rules as the real one. Handing out shared
    mutable references instead would make this fake strictly more forgiving than
    the database, and concurrency regressions would pass against it vacuously.
    """

    def __init__(self) -> None:
        self._by_id: dict[str, Conversation] = {}

    async def find_by_phone(self, phone_number: PhoneNumber) -> Conversation | None:
        found = next(
            (c for c in self._by_id.values() if c.phone_number == phone_number), None
        )
        return copy.deepcopy(found) if found else None

    async def find_by_id(self, conversation_id: str) -> Conversation | None:
        found = self._by_id.get(conversation_id)
        return copy.deepcopy(found) if found else None

    async def find_by_provider_message_id(self, provider_message_id: str) -> Conversation | None:
        found = next(
            (
                c
                for c in self._by_id.values()
                if any(m.provider_message_id == provider_message_id for m in c.messages)
            ),
            None,
        )
        return copy.deepcopy(found) if found else None

    async def save(self, conversation: Conversation) -> None:
        existing = self._by_id.get(conversation.id)

        if existing is None:
            if any(c.phone_number == conversation.phone_number for c in self._by_id.values()):
                raise DuplicateMessageError(
                    f"A conversation already exists for {conversation.phone_number}"
                )
        elif existing.version != conversation.version:
            raise ConcurrencyConflictError(
                f"Conversation {conversation.id} modified concurrently "
                f"(loaded at {conversation.version}, now {existing.version})"
            )

        incoming_ids = {m.id for m in conversation.messages}
        for other in self._by_id.values():
            if other.id == conversation.id:
                continue
            for message in other.messages:
                if message.provider_message_id is None:
                    continue
                if any(
                    m.provider_message_id == message.provider_message_id
                    and m.id not in incoming_ids
                    for m in conversation.messages
                ):
                    raise DuplicateMessageError(message.provider_message_id)

        stored = copy.deepcopy(conversation)
        stored.version = conversation.version + 1
        self._by_id[conversation.id] = stored
        conversation.version += 1

    async def list_summaries(
        self, limit: int = 50, offset: int = 0
    ) -> list[ConversationSummary]:
        return [
            ConversationSummary(
                id=c.id,
                phone_number=str(c.phone_number),
                status=c.status.value,
                message_count=len(c.messages),
            )
            for c in list(self._by_id.values())[offset : offset + limit]
        ]

    async def count_messages(self, conversation_id: str) -> int:
        conversation = self._by_id.get(conversation_id)
        return len(conversation.messages) if conversation else 0

    async def list_messages(
        self, conversation_id: str, limit: int = 50, offset: int = 0
    ) -> list[Message]:
        conversation = self._by_id.get(conversation_id)
        if conversation is None:
            return []
        return copy.deepcopy(conversation.messages[offset : offset + limit])


class FakeUserRepository:
    def __init__(self) -> None:
        self._by_email: dict[str, User] = {}

    async def find_by_email(self, email: str) -> User | None:
        return self._by_email.get(email)

    async def save(self, user: User) -> None:
        self._by_email[user.email] = user

    async def any_exists(self) -> bool:
        return bool(self._by_email)


class FakeSmsProvider:
    def __init__(self) -> None:
        self.sent: list[tuple[PhoneNumber, MessageBody]] = []

    async def send(self, to: PhoneNumber, body: MessageBody) -> str:
        self.sent.append((to, body))
        return f"SM-{uuid.uuid4().hex[:8]}"


class FakeLlmClient:
    def __init__(self, reply_text: str = "This is a mock reply.") -> None:
        self.reply_text = reply_text
        self.calls: list[list[PromptMessage]] = []

    async def generate(self, messages: list[PromptMessage]) -> Completion:
        self.calls.append(messages)
        return Completion(text=self.reply_text, model="fake-model", tokens=42)


class FakeContentModerator:
    """Allows everything by default. Tests that care about moderation set
    `inbound_decision` / `outbound_decision` explicitly, so unrelated tests
    aren't coupled to the moderation rules."""

    def __init__(
        self,
        inbound_decision: ModerationDecision | None = None,
        outbound_decision: ModerationDecision | None = None,
    ) -> None:
        self.inbound_decision = inbound_decision or ModerationDecision.allowed()
        self.outbound_decision = outbound_decision or ModerationDecision.allowed()
        self.screened_inbound: list[str] = []

    async def screen_inbound(self, text: str) -> ModerationDecision:
        self.screened_inbound.append(text)
        return self.inbound_decision

    async def screen_outbound(self, text: str) -> ModerationDecision:
        return self.outbound_decision


class FakeMessageQueue:
    """Runs tasks immediately and synchronously — sufficient for unit tests, which
    only need per-key ordering (guaranteed by the real AsyncioQueue adapter)."""

    def __init__(self) -> None:
        self.enqueued: list[str] = []

    async def enqueue(self, key: str, task: Callable[[], Awaitable[None]]) -> None:
        self.enqueued.append(key)
        await task()


class FakePasswordHasher:
    async def hash(self, plain: str) -> str:
        return f"hashed:{plain}"

    async def verify(self, plain: str, hashed: str) -> bool:
        return hashed == f"hashed:{plain}"


class FakeTokenService:
    def __init__(self) -> None:
        self._tokens: dict[str, TokenPayload] = {}

    def issue(self, user: User) -> str:
        token = f"token-{user.id}"
        self._tokens[token] = TokenPayload(user_id=user.id, email=user.email, role=user.role)
        return token

    def verify(self, token: str) -> TokenPayload:
        payload = self._tokens.get(token)
        if payload is None:
            raise InvalidTokenError("Unknown or invalid token")
        return payload
