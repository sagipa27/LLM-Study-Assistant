from typing import Protocol

from app.domain.moderation.decision import ModerationDecision


class ContentModerator(Protocol):
    async def screen_inbound(self, text: str) -> ModerationDecision:
        """Decides whether an inbound student message may reach the tutor model."""
        ...

    async def screen_outbound(self, text: str) -> ModerationDecision:
        """Last check on generated text before it is sent to the student.

        Screening the input is not sufficient on its own: a model can be steered
        into producing out-of-scope or unsafe output by input that looked benign.
        """
        ...
