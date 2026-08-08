"""Regression tests for the lost-update race that could send an LLM reply to a
user who opted out while that reply was being generated."""

import pytest

from app.application.ports.llm_client import Completion, PromptMessage
from app.application.services.prompt_builder import PromptBuilder
from app.application.use_cases.generate_reply import GenerateReply
from app.application.use_cases.send_reply import SendReply
from app.domain.conversation.conversation import Conversation
from app.domain.conversation.status import ConversationStatus
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from tests.application.fakes import (
    FakeContentModerator,
    FakeConversationRepository,
    FakeSmsProvider,
)

PHONE = PhoneNumber("+15551234567")


class OptsOutMidGenerationLlmClient:
    """Simulates the real-world interleaving: the user texts STOP while the LLM
    call is still in flight, so the reply is generated against state that is
    already stale by the time it comes back."""

    def __init__(self, repository: FakeConversationRepository, conversation_id: str) -> None:
        self._repository = repository
        self._conversation_id = conversation_id

    async def generate(self, messages: list[PromptMessage]) -> Completion:
        conversation = await self._repository.find_by_id(self._conversation_id)
        conversation.opt_out()
        await self._repository.save(conversation)
        return Completion(text="Here is your answer!", model="fake", tokens=5)


@pytest.fixture
async def scenario():
    repository = FakeConversationRepository()
    conversation = Conversation.start(PHONE)
    conversation.receive_inbound(MessageBody("What's the weather?"), provider_message_id="SM1")
    await repository.save(conversation)

    sms = FakeSmsProvider()
    send_reply = SendReply(repository, sms)
    generate_reply = GenerateReply(
        repository,
        OptsOutMidGenerationLlmClient(repository, conversation.id),
        PromptBuilder("system", history_window=10),
        send_reply,
        FakeContentModerator(),
    )
    return repository, conversation, sms, generate_reply


async def test_reply_is_not_sent_when_user_opts_out_during_generation(scenario):
    repository, conversation, sms, generate_reply = scenario

    await generate_reply.execute(conversation.id)

    assert sms.sent == [], "an LLM reply was sent to a user who had opted out"


async def test_opt_out_status_is_not_overwritten_by_stale_write(scenario):
    repository, conversation, _sms, generate_reply = scenario

    await generate_reply.execute(conversation.id)

    reloaded = await repository.find_by_id(conversation.id)
    assert reloaded.status is ConversationStatus.OPTED_OUT
