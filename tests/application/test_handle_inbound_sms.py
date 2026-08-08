import pytest

from app.application.use_cases.generate_reply import GenerateReply
from app.application.use_cases.handle_feedback import HandleFeedback
from app.application.use_cases.handle_help import HandleHelp
from app.application.use_cases.handle_inbound_sms import HandleInboundSms
from app.application.use_cases.handle_opt_in import HandleOptIn
from app.application.use_cases.handle_opt_out import HandleOptOut
from app.application.use_cases.send_reply import SendReply
from app.domain.conversation.message import MessageDirection
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from tests.application.fakes import (
    FakeContentModerator,
    FakeConversationRepository,
    FakeLlmClient,
    FakeMessageQueue,
    FakeSmsProvider,
)

PHONE = PhoneNumber("+15551234567")


@pytest.fixture
def wiring():
    conversation_repo = FakeConversationRepository()
    queue = FakeMessageQueue()
    sms = FakeSmsProvider()
    llm = FakeLlmClient()

    from app.application.services.prompt_builder import PromptBuilder

    send_reply = SendReply(conversation_repo, sms)
    generate_reply = GenerateReply(
        conversation_repo,
        llm,
        PromptBuilder("system prompt", history_window=10),
        send_reply,
        FakeContentModerator(),
    )
    handle_opt_out = HandleOptOut(conversation_repo, send_reply)
    handle_help = HandleHelp(conversation_repo, send_reply)
    handle_opt_in = HandleOptIn(conversation_repo, send_reply)
    handle_feedback = HandleFeedback(conversation_repo, send_reply)
    handle_inbound = HandleInboundSms(
        conversation_repo,
        queue,
        generate_reply,
        handle_opt_out,
        handle_help,
        handle_opt_in,
        handle_feedback,
    )
    return {
        "conversation_repo": conversation_repo,
        "queue": queue,
        "sms": sms,
        "llm": llm,
        "handle_inbound": handle_inbound,
    }


async def test_happy_path_produces_exactly_one_outbound_reply(wiring):
    result = await wiring["handle_inbound"].execute(PHONE, MessageBody("Hello!"), "SM1")

    assert not result.duplicate
    conversation = await wiring["conversation_repo"].find_by_id(result.conversation_id)
    outbound = [m for m in conversation.messages if m.direction is MessageDirection.OUTBOUND]
    assert len(outbound) == 1
    assert wiring["sms"].sent == [(PHONE, outbound[0].body)]
    assert wiring["llm"].calls  # LLM was actually invoked


async def test_duplicate_message_sid_does_not_create_second_message(wiring):
    first = await wiring["handle_inbound"].execute(PHONE, MessageBody("Hello!"), "SM1")
    second = await wiring["handle_inbound"].execute(PHONE, MessageBody("Hello again!"), "SM1")

    assert second.duplicate
    assert second.message_id == first.message_id
    conversation = await wiring["conversation_repo"].find_by_id(first.conversation_id)
    inbound = [m for m in conversation.messages if m.direction is MessageDirection.INBOUND]
    assert len(inbound) == 1


async def test_stop_triggers_confirmation_without_llm_call(wiring):
    result = await wiring["handle_inbound"].execute(PHONE, MessageBody("STOP"), "SM1")

    conversation = await wiring["conversation_repo"].find_by_id(result.conversation_id)
    outbound = [m for m in conversation.messages if m.direction is MessageDirection.OUTBOUND]
    assert len(outbound) == 1
    assert "unsubscribed" in outbound[0].body.text.lower()
    assert wiring["llm"].calls == []  # no LLM call for the opt-out confirmation


async def test_help_triggers_static_reply_without_llm_call(wiring):
    result = await wiring["handle_inbound"].execute(PHONE, MessageBody("HELP"), "SM1")

    conversation = await wiring["conversation_repo"].find_by_id(result.conversation_id)
    outbound = [m for m in conversation.messages if m.direction is MessageDirection.OUTBOUND]
    assert len(outbound) == 1
    assert wiring["llm"].calls == []


async def test_second_message_after_opt_out_does_not_trigger_llm(wiring):
    await wiring["handle_inbound"].execute(PHONE, MessageBody("STOP"), "SM1")
    result = await wiring["handle_inbound"].execute(PHONE, MessageBody("Are you there?"), "SM2")

    conversation = await wiring["conversation_repo"].find_by_id(result.conversation_id)
    outbound = [m for m in conversation.messages if m.direction is MessageDirection.OUTBOUND]
    # Only the STOP confirmation went out; the follow-up message is recorded but not replied to.
    assert len(outbound) == 1
    assert wiring["llm"].calls == []
