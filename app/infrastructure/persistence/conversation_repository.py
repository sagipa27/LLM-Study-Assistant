from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.application.ports.conversation_repository import ConversationSummary
from app.application.ports.errors import ConcurrencyConflictError, DuplicateMessageError
from app.domain.conversation.conversation import Conversation
from app.domain.conversation.feedback import FeedbackRating
from app.domain.conversation.message import Message, MessageDirection, MessageStatus
from app.domain.conversation.status import ConversationStatus
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from app.infrastructure.persistence.models import ConversationModel, MessageModel


class SqlAlchemyConversationRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def find_by_phone(self, phone_number: PhoneNumber) -> Conversation | None:
        async with self._session_factory() as session:
            stmt = (
                select(ConversationModel)
                .where(ConversationModel.phone_number == str(phone_number))
                .options(selectinload(ConversationModel.messages))
            )
            model = (await session.execute(stmt)).scalar_one_or_none()
            return self._to_domain(model) if model else None

    async def find_by_id(self, conversation_id: str) -> Conversation | None:
        async with self._session_factory() as session:
            stmt = (
                select(ConversationModel)
                .where(ConversationModel.id == conversation_id)
                .options(selectinload(ConversationModel.messages))
            )
            model = (await session.execute(stmt)).scalar_one_or_none()
            return self._to_domain(model) if model else None

    async def find_by_provider_message_id(self, provider_message_id: str) -> Conversation | None:
        async with self._session_factory() as session:
            stmt = (
                select(ConversationModel)
                .join(MessageModel)
                .where(MessageModel.provider_message_id == provider_message_id)
                .options(selectinload(ConversationModel.messages))
            )
            model = (await session.execute(stmt)).scalar_one_or_none()
            return self._to_domain(model) if model else None

    async def list_summaries(self, limit: int = 50, offset: int = 0) -> list[ConversationSummary]:
        """Read model for the list endpoint. Deliberately does NOT load messages —
        it aggregates the count in SQL, so listing conversations costs one query
        regardless of how much history each one has."""
        async with self._session_factory() as session:
            message_count = func.count(MessageModel.id)
            stmt = (
                select(
                    ConversationModel.id,
                    ConversationModel.phone_number,
                    ConversationModel.status,
                    message_count,
                )
                .outerjoin(MessageModel, MessageModel.conversation_id == ConversationModel.id)
                .group_by(
                    ConversationModel.id,
                    ConversationModel.phone_number,
                    ConversationModel.status,
                )
                .order_by(ConversationModel.id)
                .limit(limit)
                .offset(offset)
            )
            rows = (await session.execute(stmt)).all()
            return [
                ConversationSummary(
                    id=row[0], phone_number=row[1], status=row[2], message_count=row[3]
                )
                for row in rows
            ]

    async def count_messages(self, conversation_id: str) -> int:
        async with self._session_factory() as session:
            stmt = select(func.count(MessageModel.id)).where(
                MessageModel.conversation_id == conversation_id
            )
            return int((await session.execute(stmt)).scalar_one())

    async def list_messages(
        self, conversation_id: str, limit: int = 50, offset: int = 0
    ) -> list[Message]:
        async with self._session_factory() as session:
            stmt = (
                select(MessageModel)
                .where(MessageModel.conversation_id == conversation_id)
                .order_by(MessageModel.created_at, MessageModel.id)
                .limit(limit)
                .offset(offset)
            )
            models = (await session.execute(stmt)).scalars().all()
            return [self._message_to_domain(m) for m in models]

    async def save(self, conversation: Conversation) -> None:
        try:
            async with self._session_factory() as session:
                async with session.begin():
                    await self._write(session, conversation)
        except IntegrityError as exc:
            # Concurrent insert of the same provider webhook, or of a second
            # conversation for the same phone number. Both are protected by unique
            # indexes; translate into a domain-meaningful signal instead of a 500.
            raise DuplicateMessageError(str(exc)) from exc

        conversation.version += 1

    async def _write(self, session: AsyncSession, conversation: Conversation) -> None:
        stmt = (
            select(ConversationModel)
            .where(ConversationModel.id == conversation.id)
            .options(selectinload(ConversationModel.messages))
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()

        if existing is None:
            existing = ConversationModel(
                id=conversation.id,
                phone_number=str(conversation.phone_number),
                service_number=(
                    str(conversation.service_number) if conversation.service_number else None
                ),
                status=conversation.status.value,
                version=conversation.version + 1,
            )
            session.add(existing)
        else:
            if existing.version != conversation.version:
                raise ConcurrencyConflictError(
                    f"Conversation {conversation.id} was modified concurrently "
                    f"(loaded at version {conversation.version}, now {existing.version})"
                )
            existing.status = conversation.status.value
            existing.version = conversation.version + 1

        existing_by_id = {m.id: m for m in existing.messages}
        for message in conversation.messages:
            db_message = existing_by_id.get(message.id)
            if db_message is None:
                existing.messages.append(
                    MessageModel(
                        id=message.id,
                        conversation_id=conversation.id,
                        direction=message.direction.value,
                        body=message.body.text,
                        status=message.status.value,
                        provider_message_id=message.provider_message_id,
                        llm_model=message.llm_model,
                        llm_tokens=message.llm_tokens,
                        feedback=message.feedback.value if message.feedback else None,
                        is_system=message.is_system,
                        created_at=message.created_at,
                    )
                )
            else:
                db_message.status = message.status.value
                db_message.provider_message_id = message.provider_message_id
                db_message.llm_model = message.llm_model
                db_message.llm_tokens = message.llm_tokens
                db_message.feedback = message.feedback.value if message.feedback else None

    def _to_domain(self, model: ConversationModel) -> Conversation:
        messages = [
            self._message_to_domain(m) for m in sorted(model.messages, key=lambda m: m.created_at)
        ]
        return Conversation(
            id=model.id,
            phone_number=PhoneNumber(model.phone_number),
            service_number=PhoneNumber(model.service_number) if model.service_number else None,
            status=ConversationStatus(model.status),
            messages=messages,
            version=model.version,
        )

    def _message_to_domain(self, model: MessageModel) -> Message:
        return Message(
            id=model.id,
            direction=MessageDirection(model.direction),
            body=MessageBody(model.body),
            status=MessageStatus(model.status),
            provider_message_id=model.provider_message_id,
            llm_model=model.llm_model,
            llm_tokens=model.llm_tokens,
            feedback=FeedbackRating(model.feedback) if model.feedback else None,
            is_system=bool(model.is_system),
            created_at=model.created_at,
        )
