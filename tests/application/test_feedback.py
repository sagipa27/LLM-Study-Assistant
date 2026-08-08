"""Students rate a reply by texting 1 (correct/helpful) or 0 (incorrect/unhelpful)."""

import pytest

from app.application.services.prompt_builder import PromptBuilder
from app.application.use_cases.generate_reply import GenerateReply
from app.application.use_cases.handle_feedback import HandleFeedback
from app.application.use_cases.handle_help import HandleHelp
from app.application.use_cases.handle_inbound_sms import HandleInboundSms
from app.application.use_cases.handle_opt_in import HandleOptIn
from app.application.use_cases.handle_opt_out import HandleOptOut
from app.application.use_cases.send_reply import SendReply
from app.domain.conversation.feedback import FeedbackRating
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

PHONE = PhoneNumber("+34600666052")


@pytest.fixture
def wiring():
    repo, sms, llm, queue = (
        FakeConversationRepository(),
        FakeSmsProvider(),
        FakeLlmClient(),
        FakeMessageQueue(),
    )
    send = SendReply(repo, sms)
    handle_inbound = HandleInboundSms(
        repo,
        queue,
        GenerateReply(repo, llm, PromptBuilder("s", 10), send, FakeContentModerator()),
        HandleOptOut(repo, send),
        HandleHelp(repo, send),
        HandleOptIn(repo, send),
        HandleFeedback(repo, send),
    )
    return {"repo": repo, "sms": sms, "llm": llm, "handle": handle_inbound}


async def _ask_and_get_reply(wiring, sid="SM1"):
    result = await wiring["handle"].execute(PHONE, MessageBody("Explain mitosis"), sid)
    return result.conversation_id


async def _last_outbound(wiring, cid):
    conversation = await wiring["repo"].find_by_id(cid)
    return [m for m in conversation.messages if m.direction is MessageDirection.OUTBOUND][-1]


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1", FeedbackRating.POSITIVE), ("0", FeedbackRating.NEGATIVE)],
)
async def test_rating_is_attached_to_the_reply_it_follows(wiring, text, expected):
    cid = await _ask_and_get_reply(wiring)
    rated_reply = await _last_outbound(wiring, cid)

    await wiring["handle"].execute(PHONE, MessageBody(text), "SM2")

    conversation = await wiring["repo"].find_by_id(cid)
    assert conversation.find_message(rated_reply.id).feedback is expected


async def test_rating_does_not_reach_the_model(wiring):
    """A rating is not a question — answering it would cost tokens and produce
    a nonsensical reply."""
    await _ask_and_get_reply(wiring)
    calls_before = len(wiring["llm"].calls)

    await wiring["handle"].execute(PHONE, MessageBody("1"), "SM2")

    assert len(wiring["llm"].calls) == calls_before


async def test_rating_is_acknowledged(wiring):
    await _ask_and_get_reply(wiring)
    before = len(wiring["sms"].sent)

    await wiring["handle"].execute(PHONE, MessageBody("1"), "SM2")

    assert len(wiring["sms"].sent) == before + 1
    assert "thanks" in wiring["sms"].sent[-1][1].text.lower()


async def test_a_digit_after_an_already_rated_reply_is_a_question(wiring):
    """The escape hatch for the scheme's inherent ambiguity: once a reply has
    been rated, a further `1` is content again, so a student who meant to answer
    "1" can simply send it twice.

    Known limitation, accepted because the brief specifies bare 1/0: the *first*
    digit after any reply is always read as a rating, even when the student
    meant it as an answer. The acknowledgement text is what makes that
    recoverable — it tells them the digit was taken as feedback.
    """
    await _ask_and_get_reply(wiring)
    await wiring["handle"].execute(PHONE, MessageBody("1"), "SM2")  # rates the reply
    calls_before = len(wiring["llm"].calls)

    await wiring["handle"].execute(PHONE, MessageBody("1"), "SM3")

    assert len(wiring["llm"].calls) > calls_before, "second digit should be a question"


async def test_rating_the_same_reply_twice_does_not_double_count(wiring):
    cid = await _ask_and_get_reply(wiring)
    rated = await _last_outbound(wiring, cid)

    await wiring["handle"].execute(PHONE, MessageBody("1"), "SM2")
    await wiring["handle"].execute(PHONE, MessageBody("0"), "SM3")

    conversation = await wiring["repo"].find_by_id(cid)
    assert conversation.find_message(rated.id).feedback is FeedbackRating.POSITIVE


async def test_digit_before_any_reply_is_treated_as_a_question(wiring):
    await wiring["handle"].execute(PHONE, MessageBody("1"), "SM1")
    assert wiring["llm"].calls, "nothing to rate, so it is just a message"


async def test_feedback_survives_a_round_trip_through_the_repository(wiring):
    cid = await _ask_and_get_reply(wiring)
    rated = await _last_outbound(wiring, cid)
    await wiring["handle"].execute(PHONE, MessageBody("0"), "SM2")

    reloaded = await wiring["repo"].find_by_id(cid)

    assert reloaded.find_message(rated.id).feedback is FeedbackRating.NEGATIVE
