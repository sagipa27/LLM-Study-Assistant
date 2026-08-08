import pytest

from app.application.ports.errors import ConcurrencyConflictError, DuplicateMessageError
from app.domain.conversation.conversation import Conversation
from app.domain.conversation.message import MessageStatus
from app.domain.conversation.status import ConversationStatus
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from app.infrastructure.persistence.conversation_repository import (
    SqlAlchemyConversationRepository,
)

PHONE = PhoneNumber("+15551234567")


async def test_save_and_find_by_id_round_trips(session_factory):
    repo = SqlAlchemyConversationRepository(session_factory)
    conversation = Conversation.start(PHONE)
    conversation.receive_inbound(MessageBody("Hello!"), provider_message_id="SM1")
    await repo.save(conversation)

    loaded = await repo.find_by_id(conversation.id)

    assert loaded is not None
    assert loaded.id == conversation.id
    assert loaded.phone_number == PHONE
    assert len(loaded.messages) == 1
    assert loaded.messages[0].body.text == "Hello!"


async def test_find_by_phone(session_factory):
    repo = SqlAlchemyConversationRepository(session_factory)
    conversation = Conversation.start(PHONE)
    await repo.save(conversation)

    loaded = await repo.find_by_phone(PHONE)
    assert loaded is not None
    assert loaded.id == conversation.id


async def test_find_by_phone_missing_returns_none(session_factory):
    repo = SqlAlchemyConversationRepository(session_factory)
    assert await repo.find_by_phone(PHONE) is None


async def test_find_by_provider_message_id(session_factory):
    repo = SqlAlchemyConversationRepository(session_factory)
    conversation = Conversation.start(PHONE)
    conversation.receive_inbound(MessageBody("Hi"), provider_message_id="SM-INBOUND-1")
    await repo.save(conversation)

    found = await repo.find_by_provider_message_id("SM-INBOUND-1")
    assert found is not None
    assert found.id == conversation.id

    assert await repo.find_by_provider_message_id("SM-UNKNOWN") is None


async def test_second_save_updates_existing_conversation_and_messages(session_factory):
    repo = SqlAlchemyConversationRepository(session_factory)
    conversation = Conversation.start(PHONE)
    message = conversation.receive_inbound(MessageBody("Hi"), provider_message_id="SM1")
    await repo.save(conversation)

    reply = conversation.record_outbound_reply(MessageBody("Hello back!"))
    conversation.mark_reply_sent(reply.id, provider_message_id="SM-OUT-1")
    await repo.save(conversation)

    loaded = await repo.find_by_id(conversation.id)
    assert len(loaded.messages) == 2
    outbound = loaded.find_message(reply.id)
    assert outbound.status is MessageStatus.SENT
    assert outbound.provider_message_id == "SM-OUT-1"
    assert loaded.find_message(message.id) is not None


async def test_list_summaries(session_factory):
    repo = SqlAlchemyConversationRepository(session_factory)
    await repo.save(Conversation.start(PhoneNumber("+15551111111")))

    busy = Conversation.start(PhoneNumber("+15552222222"))
    busy.receive_inbound(MessageBody("one"), provider_message_id="SM-A")
    busy.receive_inbound(MessageBody("two"), provider_message_id="SM-B")
    await repo.save(busy)

    summaries = await repo.list_summaries(limit=10, offset=0)

    assert len(summaries) == 2
    by_phone = {s.phone_number: s for s in summaries}
    assert by_phone["+15551111111"].message_count == 0
    assert by_phone["+15552222222"].message_count == 2


async def test_list_messages_paginates(session_factory):
    repo = SqlAlchemyConversationRepository(session_factory)
    conversation = Conversation.start(PHONE)
    for i in range(5):
        conversation.receive_inbound(MessageBody(f"msg {i}"), provider_message_id=f"SM{i}")
    await repo.save(conversation)

    page = await repo.list_messages(conversation.id, limit=2, offset=1)

    assert [m.body.text for m in page] == ["msg 1", "msg 2"]
    assert await repo.count_messages(conversation.id) == 5


async def test_save_rejects_stale_write(session_factory):
    """Optimistic locking: a second writer holding a stale copy must not clobber
    the first writer's changes. This is the STOP-compliance guard."""
    repo = SqlAlchemyConversationRepository(session_factory)
    conversation = Conversation.start(PHONE)
    await repo.save(conversation)

    first = await repo.find_by_id(conversation.id)
    second = await repo.find_by_id(conversation.id)  # same version, stale after first saves

    first.opt_out()
    await repo.save(first)

    second.receive_inbound(MessageBody("hi"), provider_message_id="SM-STALE")
    with pytest.raises(ConcurrencyConflictError):
        await repo.save(second)

    reloaded = await repo.find_by_id(conversation.id)
    assert reloaded.status is ConversationStatus.OPTED_OUT  # opt-out survived


async def test_duplicate_provider_message_id_raises_duplicate_error(session_factory):
    """The unique index is the real dedupe guard against concurrent webhook
    retries; it must surface as DuplicateMessageError, not a raw IntegrityError."""
    repo = SqlAlchemyConversationRepository(session_factory)

    first = Conversation.start(PhoneNumber("+15551111111"))
    first.receive_inbound(MessageBody("hi"), provider_message_id="SM-DUP")
    await repo.save(first)

    second = Conversation.start(PhoneNumber("+15553333333"))
    second.receive_inbound(MessageBody("hi again"), provider_message_id="SM-DUP")
    with pytest.raises(DuplicateMessageError):
        await repo.save(second)


async def test_duplicate_phone_number_raises_duplicate_error(session_factory):
    """Two concurrent first-messages from the same new number both call
    Conversation.start(); the unique index on phone_number catches the loser."""
    repo = SqlAlchemyConversationRepository(session_factory)
    await repo.save(Conversation.start(PHONE))

    with pytest.raises(DuplicateMessageError):
        await repo.save(Conversation.start(PHONE))
