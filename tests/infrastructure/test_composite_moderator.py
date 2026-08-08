from app.domain.moderation.decision import ModerationDecision, ModerationOutcome
from app.infrastructure.moderation.composite_moderator import CompositeContentModerator


class RecordingModerator:
    def __init__(self, decision: ModerationDecision) -> None:
        self.decision = decision
        self.called = False

    async def screen_inbound(self, text: str) -> ModerationDecision:
        self.called = True
        return self.decision

    async def screen_outbound(self, text: str) -> ModerationDecision:
        self.called = True
        return self.decision


async def test_stops_at_first_refusal_without_calling_later_moderators():
    """The expensive LLM classifier must not be invoked for a message the free
    deterministic layer already rejected."""
    first = RecordingModerator(ModerationDecision.refused(ModerationOutcome.CRISIS))
    second = RecordingModerator(ModerationDecision.allowed())

    decision = await CompositeContentModerator([first, second]).screen_inbound("text")

    assert decision.outcome is ModerationOutcome.CRISIS
    assert first.called
    assert not second.called, "later moderators should be skipped after a refusal"


async def test_runs_all_moderators_when_everything_allows():
    first = RecordingModerator(ModerationDecision.allowed())
    second = RecordingModerator(ModerationDecision.refused(ModerationOutcome.OFF_TOPIC))

    decision = await CompositeContentModerator([first, second]).screen_inbound("text")

    assert decision.outcome is ModerationOutcome.OFF_TOPIC
    assert first.called and second.called


async def test_allows_when_no_moderator_objects():
    moderators = [RecordingModerator(ModerationDecision.allowed()) for _ in range(3)]
    assert (await CompositeContentModerator(moderators).screen_inbound("text")).is_allowed
