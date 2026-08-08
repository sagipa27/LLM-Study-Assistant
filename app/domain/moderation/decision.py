from dataclasses import dataclass
from enum import StrEnum


class ModerationOutcome(StrEnum):
    """What to do with an inbound message before it reaches the tutor."""

    ALLOWED = "allowed"
    # In-scope subject matter, but the message is trying to manipulate the
    # assistant rather than learn something.
    INJECTION = "injection"
    # A legitimate question, just not about anything this service teaches.
    OFF_TOPIC = "off_topic"
    # Content we will not engage with regardless of framing.
    DISALLOWED = "disallowed"
    # Possible self-harm or abuse disclosure. Deliberately NOT a refusal: a
    # student in crisis must get support resources, never "I can only help with
    # your coursework".
    CRISIS = "crisis"


@dataclass(frozen=True, slots=True)
class ModerationDecision:
    outcome: ModerationOutcome
    reason: str = ""

    @property
    def is_allowed(self) -> bool:
        return self.outcome is ModerationOutcome.ALLOWED

    @property
    def needs_llm_reply(self) -> bool:
        """Only allowed messages reach the model. Everything else is answered
        from a fixed, reviewed response — cheaper, and it means a blocked
        message can never influence generation."""
        return self.is_allowed

    @classmethod
    def allowed(cls) -> "ModerationDecision":
        return cls(ModerationOutcome.ALLOWED)

    @classmethod
    def refused(cls, outcome: ModerationOutcome, reason: str = "") -> "ModerationDecision":
        if outcome is ModerationOutcome.ALLOWED:
            raise ValueError("refused() requires a non-ALLOWED outcome")
        return cls(outcome, reason)
