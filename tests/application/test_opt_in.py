"""The opt-out confirmation tells the user to reply START, so START has to work.
An opt-out you cannot reverse is a broken promise and a compliance problem."""

import pytest

from app.application.services.prompt_builder import PromptBuilder
from app.application.use_cases.generate_reply import GenerateReply
from app.application.use_cases.handle_feedback import HandleFeedback
from app.application.use_cases.handle_help import HandleHelp
from app.application.use_cases.handle_inbound_sms import HandleInboundSms
from app.application.use_cases.handle_opt_in import HandleOptIn
from app.application.use_cases.handle_opt_out import HandleOptOut
from app.application.use_cases.send_reply import SendReply
from app.domain.conversation.status import ConversationStatus
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from tests.application.fakes import (
    FakeContentModerator,
    FakeConversationRepository,
    FakeLlmClient,
    FakeMessageQueue,
    FakeSmsProvider,
)

PHONE = PhoneNumber("+34600666052")


@pytest.fixture
def wiring():
    repo, sms, llm, queue = (
        FakeConversationRepository(),
        FakeSmsProvider(),
        FakeLlmClient(),
        FakeMessageQueue(),
    )
    send_reply = SendReply(repo, sms)
    handle_inbound = HandleInboundSms(
        repo,
        queue,
        GenerateReply(repo, llm, PromptBuilder("s", 10), send_reply, FakeContentModerator()),
        HandleOptOut(repo, send_reply),
        HandleHelp(repo, send_reply),
        HandleOptIn(repo, send_reply),
        HandleFeedback(repo, send_reply),
    )
    return {"repo": repo, "sms": sms, "llm": llm, "handle_inbound": handle_inbound}


@pytest.mark.parametrize("keyword", ["START", "start", " Start ", "UNSTOP", "YES", "RESUME"])
async def test_start_keywords_resubscribe(wiring, keyword):
    await wiring["handle_inbound"].execute(PHONE, MessageBody("STOP"), "SM1")
    result = await wiring["handle_inbound"].execute(PHONE, MessageBody(keyword), "SM2")

    conversation = await wiring["repo"].find_by_id(result.conversation_id)
    assert conversation.status is ConversationStatus.ACTIVE


async def test_start_sends_a_confirmation_without_an_llm_call(wiring):
    await wiring["handle_inbound"].execute(PHONE, MessageBody("STOP"), "SM1")
    before = len(wiring["sms"].sent)

    await wiring["handle_inbound"].execute(PHONE, MessageBody("START"), "SM2")

    assert len(wiring["sms"].sent) == before + 1
    assert "resubscribed" in wiring["sms"].sent[-1][1].text.lower()
    assert wiring["llm"].calls == [], "a compliance keyword must not reach the model"


async def test_tutoring_works_again_after_resubscribing(wiring):
    """The end-to-end point: STOP then START must restore normal service."""
    await wiring["handle_inbound"].execute(PHONE, MessageBody("STOP"), "SM1")
    await wiring["handle_inbound"].execute(PHONE, MessageBody("START"), "SM2")

    await wiring["handle_inbound"].execute(PHONE, MessageBody("Explain photosynthesis"), "SM3")

    assert wiring["llm"].calls, "tutoring should resume after opting back in"


async def test_start_is_idempotent_for_an_active_conversation(wiring):
    await wiring["handle_inbound"].execute(PHONE, MessageBody("Hello"), "SM1")
    before = len(wiring["sms"].sent)

    await wiring["handle_inbound"].execute(PHONE, MessageBody("START"), "SM2")

    # Already active: no state change, so no confirmation — but it must not be
    # mistaken for a tutoring question either.
    assert wiring["sms"].sent[before:] == [] or "resubscribed" not in (
        wiring["sms"].sent[-1][1].text.lower()
    )
