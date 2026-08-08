from dataclasses import dataclass

from app.domain.conversation.feedback import FeedbackRating

MAX_LENGTH = 1600  # Twilio's limit for a single concatenated (multi-segment) SMS
_SINGLE_SEGMENT_LIMIT = 160
_CONCAT_SEGMENT_LIMIT = 153  # GSM-7 concatenated segments reserve headroom for the UDH

_STOP_KEYWORDS = {"stop", "stopall", "unsubscribe", "cancel", "end", "quit"}
_HELP_KEYWORDS = {"help", "info"}
# Carriers expect opt-in to be as easy as opt-out, and the opt-out confirmation
# we send explicitly tells the user to reply START — so this has to work.
_START_KEYWORDS = {"start", "unstop", "yes", "resume"}


@dataclass(frozen=True, slots=True)
class MessageBody:
    """The text content of an SMS message."""

    text: str

    def __post_init__(self) -> None:
        if not self.text or not self.text.strip():
            raise ValueError("Message body cannot be empty")
        if len(self.text) > MAX_LENGTH:
            raise ValueError(f"Message body exceeds max length of {MAX_LENGTH} characters")

    @classmethod
    def truncated(cls, text: str) -> "MessageBody":
        """Builds a body that always fits, cutting at a word boundary if needed.

        A model asked for short answers will occasionally ignore that. Raising
        on the over-long result loses the reply entirely, which is a much worse
        outcome than delivering a clipped one — so generated text goes through
        here rather than the strict constructor.
        """
        if len(text) <= MAX_LENGTH:
            return cls(text)

        cut = text[: MAX_LENGTH - 1]
        boundary = cut.rfind(" ")
        # Only honour the word boundary if it isn't throwing away a lot of text.
        if boundary > int(MAX_LENGTH * 0.8):
            cut = cut[:boundary]
        return cls(cut.rstrip() + "…")

    @property
    def segment_count(self) -> int:
        length = len(self.text)
        if length <= _SINGLE_SEGMENT_LIMIT:
            return 1
        return -(-length // _CONCAT_SEGMENT_LIMIT)  # ceil division

    @property
    def is_stop_keyword(self) -> bool:
        return self.text.strip().lower() in _STOP_KEYWORDS

    @property
    def is_help_keyword(self) -> bool:
        return self.text.strip().lower() in _HELP_KEYWORDS

    @property
    def is_start_keyword(self) -> bool:
        return self.text.strip().lower() in _START_KEYWORDS

    @property
    def feedback_rating(self) -> FeedbackRating | None:
        """`1`/`0` rating of the previous reply, or None.

        Only the bare digit counts — whether it is *treated* as feedback also
        depends on there being an unrated reply to attach it to, which the
        aggregate decides. See Conversation.record_feedback.
        """
        return FeedbackRating.from_text(self.text)

    def __str__(self) -> str:
        return self.text
