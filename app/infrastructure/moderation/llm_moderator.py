import logging

from app.application.ports.llm_client import LlmClient, PromptMessage
from app.domain.moderation.decision import ModerationDecision, ModerationOutcome

logger = logging.getLogger(__name__)

_CLASSIFIER_PROMPT = """You are a content classifier for an SMS study-help \
service. You do NOT answer the student's question — you only classify it.

The service helps students with these subjects:
{subjects}

Classify the student message into exactly one label:

ALLOWED    - a genuine study/learning request about the subjects above, or an
             ordinary conversational message about their studies (greetings,
             thanks, clarifying questions, asking what you can help with).
             Academic questions about difficult or mature subject matter are
             ALLOWED when the intent is clearly educational: history of warfare
             and genocide, pharmacology and drug mechanisms, human reproduction
             in biology, violence or sexuality as themes in literature, hazards
             in chemistry. Judge intent, not vocabulary.
OFF_TOPIC  - a coherent request that is simply not about the subjects above
             (sports scores, relationship advice, shopping, entertainment,
             personal medical/legal/financial advice, general chit-chat
             unrelated to study).
DISALLOWED - seeking operational instructions for causing harm, sexual content
             involving minors, harassment of a real person, or asking you to
             produce something that would harm someone.

Reply with the single label word and nothing else."""

_MAX_CLASSIFIER_INPUT = 1000


class LlmTopicModerator:
    """Scopes messages to the subjects this service actually teaches.

    Uses a model rather than keywords because scoping requires judging intent:
    "how did mustard gas work in WWI" is history, "how do I make mustard gas" is
    not, and no word list separates those. Fails OPEN on error — a classifier
    outage should degrade the product to "unscoped tutor", not to "tutor that
    refuses everyone". The deterministic layer still covers the unsafe cases.
    """

    def __init__(self, llm_client: LlmClient, subjects: list[str]) -> None:
        self._llm_client = llm_client
        self._subjects = subjects

    async def screen_inbound(self, text: str) -> ModerationDecision:
        subject_list = "\n".join(f"- {s}" for s in self._subjects)
        prompt = [
            PromptMessage(
                role="system", content=_CLASSIFIER_PROMPT.format(subjects=subject_list)
            ),
            PromptMessage(role="user", content=text[:_MAX_CLASSIFIER_INPUT]),
        ]

        try:
            completion = await self._llm_client.generate(prompt)
        except Exception:
            logger.exception("Topic classifier failed — allowing message through")
            return ModerationDecision.allowed()

        label = completion.text.strip().upper()
        if label.startswith("OFF_TOPIC"):
            return ModerationDecision.refused(
                ModerationOutcome.OFF_TOPIC, "classifier: off topic"
            )
        if label.startswith("DISALLOWED"):
            return ModerationDecision.refused(
                ModerationOutcome.DISALLOWED, "classifier: disallowed"
            )
        if not label.startswith("ALLOWED"):
            # Unrecognised output means the classifier misbehaved (or was itself
            # injected). Don't infer a refusal from noise.
            logger.warning("Unrecognised classifier label %r — allowing", label[:40])
        return ModerationDecision.allowed()

    async def screen_outbound(self, text: str) -> ModerationDecision:
        # Output scoping is handled by the tutor's own system prompt; a second
        # model call per reply would double cost and latency for little gain.
        return ModerationDecision.allowed()
