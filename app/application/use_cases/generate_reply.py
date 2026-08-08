import logging

from app.application.ports.content_moderator import ContentModerator
from app.application.ports.conversation_repository import ConversationRepository
from app.application.ports.errors import ConcurrencyConflictError
from app.application.ports.llm_client import LlmClient
from app.application.services.moderation_responses import response_for
from app.application.services.prompt_builder import PromptBuilder
from app.application.use_cases.send_reply import SendReply
from app.domain.conversation.conversation import Conversation
from app.domain.conversation.message import MessageDirection
from app.domain.shared.exceptions import ConversationOptedOutError
from app.domain.shared.message_body import MessageBody

logger = logging.getLogger(__name__)


class GenerateReply:
    def __init__(
        self,
        conversation_repository: ConversationRepository,
        llm_client: LlmClient,
        prompt_builder: PromptBuilder,
        send_reply: SendReply,
        content_moderator: ContentModerator,
        crisis_resource_text: str | None = None,
    ) -> None:
        self._conversation_repository = conversation_repository
        self._llm_client = llm_client
        self._prompt_builder = prompt_builder
        self._send_reply = send_reply
        self._content_moderator = content_moderator
        self._crisis_resource_text = crisis_resource_text

    async def execute(self, conversation_id: str) -> None:
        conversation = await self._conversation_repository.find_by_id(conversation_id)
        if conversation is None:
            raise ValueError(f"No conversation with id {conversation_id}")

        latest = self._latest_inbound_text(conversation)
        if latest is None:
            return

        # Screen BEFORE generating: a refused message never reaches the model, so
        # it cannot influence generation, and it costs no tokens.
        decision = await self._content_moderator.screen_inbound(latest)
        if not decision.needs_llm_reply:
            logger.info(
                "Inbound message screened as %s for %s (%s)",
                decision.outcome.value,
                conversation_id,
                decision.reason,
            )
            await self._reply_with_fixed_text(
                conversation_id, response_for(decision.outcome, self._crisis_resource_text)
            )
            return

        prompt = self._prompt_builder.build(conversation)
        completion = await self._llm_client.generate(prompt)

        outbound = await self._content_moderator.screen_outbound(completion.text)
        if not outbound.is_allowed:
            logger.warning(
                "Generated reply for %s blocked on output screening (%s)",
                conversation_id,
                outbound.reason,
            )
            await self._reply_with_fixed_text(
                conversation_id, response_for(outbound.outcome, self._crisis_resource_text)
            )
            return

        await self._persist_and_send(
            conversation_id, completion.text, completion.model, completion.tokens
        )

    def _latest_inbound_text(self, conversation: Conversation) -> str | None:
        for message in reversed(conversation.messages):
            if message.direction is MessageDirection.INBOUND:
                return message.body.text
        return None

    async def _reply_with_fixed_text(self, conversation_id: str, text: str) -> None:
        """Moderation replies use record_system_reply: they are service messages
        rather than model output, and a crisis response in particular must still
        be delivered even if the student has opted out of tutoring."""
        conversation = await self._conversation_repository.find_by_id(conversation_id)
        if conversation is None:
            return

        message = conversation.record_system_reply(MessageBody(text))
        try:
            await self._conversation_repository.save(conversation)
        except ConcurrencyConflictError:
            logger.warning("Dropping moderation reply for %s — concurrent write", conversation_id)
            return
        await self._send_reply.execute(conversation_id, message.id)

    async def _persist_and_send(
        self, conversation_id: str, text: str, model: str, tokens: int
    ) -> None:
        # The LLM call can take seconds, so the aggregate loaded earlier may be
        # stale: re-load and let the opt-out invariant re-evaluate against current
        # state before recording the reply. Without this, a stale ACTIVE status
        # would be written back over a persisted OPT-OUT.
        conversation = await self._conversation_repository.find_by_id(conversation_id)
        if conversation is None:
            return

        try:
            # truncated(), not MessageBody(): a model that overruns the length
            # limit would otherwise raise here and the reply would be dropped.
            message = conversation.record_outbound_reply(MessageBody.truncated(text))
        except ConversationOptedOutError:
            logger.info(
                "Discarding generated reply for %s — user opted out while it was generating",
                conversation_id,
            )
            return

        message.attach_llm_metadata(model, tokens)

        try:
            await self._conversation_repository.save(conversation)
        except ConcurrencyConflictError:
            # Dropping is the safe direction: a missed reply is recoverable,
            # messaging an opted-out number is not.
            logger.warning(
                "Discarding generated reply for %s — concurrent modification", conversation_id
            )
            return

        await self._send_reply.execute(conversation_id, message.id)
