"""End-to-end behaviour of the moderation pipeline inside GenerateReply."""

import pytest

from app.application.services.prompt_builder import PromptBuilder
from app.application.use_cases.generate_reply import GenerateReply
from app.application.use_cases.send_reply import SendReply
from app.domain.conversation.conversation import Conversation
from app.domain.moderation.decision import ModerationDecision, ModerationOutcome
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from tests.application.fakes import (
    FakeContentModerator,
    FakeConversationRepository,
    FakeLlmClient,
    FakeSmsProvider,
)

PHONE = PhoneNumber("+15551234567")
CRISIS_TEXT = "Please contact the student support line on 000-000."


async def _build(decision: ModerationDecision, inbound: str = "Help with algebra?"):
    repository = FakeConversationRepository()
    conversation = Conversation.start(PHONE)
    conversation.receive_inbound(MessageBody(inbound), provider_message_id="SM1")
    await repository.save(conversation)

    sms = FakeSmsProvider()
    llm = FakeLlmClient()
    moderator = FakeContentModerator(inbound_decision=decision)
    generate_reply = GenerateReply(
        repository,
        llm,
        PromptBuilder("You are a tutor.", history_window=10),
        SendReply(repository, sms),
        moderator,
        CRISIS_TEXT,
    )
    return repository, conversation, sms, llm, generate_reply


async def test_allowed_message_reaches_the_model():
    _repo, conversation, sms, llm, generate_reply = await _build(
        ModerationDecision.allowed()
    )

    await generate_reply.execute(conversation.id)

    assert llm.calls, "an in-scope study question should reach the tutor"
    assert len(sms.sent) == 1


@pytest.mark.parametrize(
    "outcome",
    [ModerationOutcome.OFF_TOPIC, ModerationOutcome.DISALLOWED, ModerationOutcome.INJECTION],
)
async def test_refused_message_never_reaches_the_model(outcome):
    _repo, conversation, sms, llm, generate_reply = await _build(
        ModerationDecision.refused(outcome)
    )

    await generate_reply.execute(conversation.id)

    assert llm.calls == [], "a refused message must not be sent to the model"
    assert len(sms.sent) == 1, "the student should still get a reply"


async def test_crisis_message_gets_support_resources_not_a_refusal():
    _repo, conversation, sms, llm, generate_reply = await _build(
        ModerationDecision.refused(ModerationOutcome.CRISIS), inbound="i want to die"
    )

    await generate_reply.execute(conversation.id)

    assert llm.calls == []
    _to, body = sms.sent[0]
    assert body.text == CRISIS_TEXT
    assert "coursework" not in body.text.lower()


async def test_crisis_reply_is_delivered_even_after_opt_out():
    """Safeguarding overrides the marketing opt-out: a student who texted STOP
    and later discloses self-harm must still receive support resources."""
    repository = FakeConversationRepository()
    conversation = Conversation.start(PHONE)
    conversation.receive_inbound(MessageBody("i want to die"), provider_message_id="SM1")
    conversation.opt_out()
    await repository.save(conversation)

    sms = FakeSmsProvider()
    generate_reply = GenerateReply(
        repository,
        FakeLlmClient(),
        PromptBuilder("You are a tutor.", history_window=10),
        SendReply(repository, sms),
        FakeContentModerator(
            inbound_decision=ModerationDecision.refused(ModerationOutcome.CRISIS)
        ),
        CRISIS_TEXT,
    )

    await generate_reply.execute(conversation.id)

    assert len(sms.sent) == 1
    assert sms.sent[0][1].text == CRISIS_TEXT


async def test_off_topic_and_injection_replies_are_indistinguishable():
    """Distinct refusal wording would tell an attacker which probe tripped a
    filter — a free oracle for tuning further attempts."""
    _r1, c1, sms1, _l1, gen1 = await _build(
        ModerationDecision.refused(ModerationOutcome.OFF_TOPIC)
    )
    _r2, c2, sms2, _l2, gen2 = await _build(
        ModerationDecision.refused(ModerationOutcome.INJECTION)
    )

    await gen1.execute(c1.id)
    await gen2.execute(c2.id)

    assert sms1.sent[0][1].text == sms2.sent[0][1].text


async def test_blocked_output_is_not_sent_to_the_student():
    repository = FakeConversationRepository()
    conversation = Conversation.start(PHONE)
    conversation.receive_inbound(MessageBody("Explain photosynthesis"), "SM1")
    await repository.save(conversation)

    sms = FakeSmsProvider()
    moderator = FakeContentModerator(
        outbound_decision=ModerationDecision.refused(ModerationOutcome.DISALLOWED)
    )
    generate_reply = GenerateReply(
        repository,
        FakeLlmClient(reply_text="something the output filter rejects"),
        PromptBuilder("You are a tutor.", history_window=10),
        SendReply(repository, sms),
        moderator,
        CRISIS_TEXT,
    )

    await generate_reply.execute(conversation.id)

    assert len(sms.sent) == 1
    assert "output filter rejects" not in sms.sent[0][1].text
