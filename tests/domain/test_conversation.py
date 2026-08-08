import pytest

from app.domain.conversation.conversation import Conversation
from app.domain.conversation.events import (
    InboundMessageReceived,
    ReplyGenerated,
    ReplySent,
    UserOptedOut,
)
from app.domain.conversation.message import MessageDirection, MessageStatus
from app.domain.conversation.status import ConversationStatus
from app.domain.shared.exceptions import ConversationOptedOutError
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber


@pytest.fixture
def conversation():
    return Conversation.start(PhoneNumber("+15551234567"))


def test_start_creates_active_conversation(conversation):
    assert conversation.status is ConversationStatus.ACTIVE
    assert conversation.messages == []


def test_receive_inbound_appends_message_and_raises_event(conversation):
    message = conversation.receive_inbound(MessageBody("Hi there"), provider_message_id="SM123")

    assert message.direction is MessageDirection.INBOUND
    assert message.status is MessageStatus.RECEIVED
    assert conversation.messages == [message]

    events = conversation.pop_events()
    assert len(events) == 1
    assert isinstance(events[0], InboundMessageReceived)
    assert events[0].message_id == message.id


def test_stop_keyword_opts_out_and_raises_both_events(conversation):
    conversation.receive_inbound(MessageBody("STOP"), provider_message_id="SM1")

    assert conversation.status is ConversationStatus.OPTED_OUT
    events = conversation.pop_events()
    assert any(isinstance(e, InboundMessageReceived) for e in events)
    assert any(isinstance(e, UserOptedOut) for e in events)


def test_opt_out_is_idempotent(conversation):
    conversation.opt_out()
    conversation.pop_events()
    conversation.opt_out()
    assert conversation.pop_events() == []


def test_system_reply_bypasses_opted_out_invariant(conversation):
    conversation.opt_out()
    message = conversation.record_system_reply(MessageBody("You have been unsubscribed."))
    assert message.status is MessageStatus.QUEUED
    assert message in conversation.messages


def test_cannot_reply_to_opted_out_conversation(conversation):
    conversation.opt_out()
    with pytest.raises(ConversationOptedOutError):
        conversation.record_outbound_reply(MessageBody("Hello!"))


def test_record_outbound_reply_appends_message_and_event(conversation):
    message = conversation.record_outbound_reply(MessageBody("Hello!"))

    assert message.direction is MessageDirection.OUTBOUND
    assert message.status is MessageStatus.QUEUED
    events = conversation.pop_events()
    assert any(isinstance(e, ReplyGenerated) for e in events)


def test_mark_reply_sent_updates_status_and_raises_event(conversation):
    message = conversation.record_outbound_reply(MessageBody("Hello!"))
    conversation.pop_events()

    conversation.mark_reply_sent(message.id, provider_message_id="SM999")

    assert message.status is MessageStatus.SENT
    assert message.provider_message_id == "SM999"
    events = conversation.pop_events()
    assert any(isinstance(e, ReplySent) for e in events)


def test_recent_history_respects_limit(conversation):
    for i in range(5):
        conversation.receive_inbound(MessageBody(f"msg {i}"), provider_message_id=f"SM{i}")

    assert len(conversation.recent_history(3)) == 3
    assert [m.body.text for m in conversation.recent_history(3)] == ["msg 2", "msg 3", "msg 4"]
