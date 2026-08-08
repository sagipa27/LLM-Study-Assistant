import pytest

from app.application.use_cases.handle_delivery_status import HandleDeliveryStatus
from app.domain.conversation.conversation import Conversation
from app.domain.conversation.message import MessageStatus
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from tests.application.fakes import FakeConversationRepository

PHONE = PhoneNumber("+15551234567")


@pytest.fixture
async def conversation_with_outbound():
    repo = FakeConversationRepository()
    conversation = Conversation.start(PHONE)
    message = conversation.record_outbound_reply(MessageBody("Hi!"))
    conversation.mark_reply_sent(message.id, provider_message_id="SM-OUT-1")
    await repo.save(conversation)
    return repo, conversation, message


async def test_delivered_status_updates_message(conversation_with_outbound):
    repo, conversation, message = conversation_with_outbound
    use_case = HandleDeliveryStatus(repo)

    await use_case.execute("SM-OUT-1", "delivered")

    updated = await repo.find_by_id(conversation.id)
    assert updated.find_message(message.id).status is MessageStatus.DELIVERED


async def test_failed_status_updates_message(conversation_with_outbound):
    repo, conversation, message = conversation_with_outbound
    use_case = HandleDeliveryStatus(repo)

    await use_case.execute("SM-OUT-1", "failed")

    updated = await repo.find_by_id(conversation.id)
    assert updated.find_message(message.id).status is MessageStatus.FAILED


async def test_unknown_provider_message_id_is_ignored(conversation_with_outbound):
    repo, _conversation, _message = conversation_with_outbound
    use_case = HandleDeliveryStatus(repo)

    await use_case.execute("SM-UNKNOWN", "delivered")  # should not raise
