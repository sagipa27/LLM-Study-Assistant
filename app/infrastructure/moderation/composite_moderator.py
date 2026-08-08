from app.application.ports.content_moderator import ContentModerator
from app.domain.moderation.decision import ModerationDecision


class CompositeContentModerator:
    """Runs moderators in order and stops at the first refusal.

    Order matters: the deterministic moderator goes first so that crisis and
    injection detection cost nothing, add no latency, and keep working when the
    LLM provider is unavailable. The classifier only sees messages that already
    passed the cheap checks.
    """

    def __init__(self, moderators: list[ContentModerator]) -> None:
        self._moderators = moderators

    async def screen_inbound(self, text: str) -> ModerationDecision:
        for moderator in self._moderators:
            decision = await moderator.screen_inbound(text)
            if not decision.is_allowed:
                return decision
        return ModerationDecision.allowed()

    async def screen_outbound(self, text: str) -> ModerationDecision:
        for moderator in self._moderators:
            decision = await moderator.screen_outbound(text)
            if not decision.is_allowed:
                return decision
        return ModerationDecision.allowed()
