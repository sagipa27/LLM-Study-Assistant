from enum import StrEnum

# 👍/👎 arrive with variation selectors and skin-tone modifiers depending on the
# handset, so the raw text is normalised before comparison rather than matched
# against a fixed list of byte sequences.
_POSITIVE_TOKENS = {"1", "👍", "+1", "y", "yes"}
_NEGATIVE_TOKENS = {"0", "👎", "-1", "n", "no"}
_EMOJI_MODIFIERS = ("️", "︎", "\U0001f3fb", "\U0001f3fc", "\U0001f3fd", "\U0001f3fe", "\U0001f3ff")


def _normalise(text: str) -> str:
    cleaned = text.strip().lower()
    for modifier in _EMOJI_MODIFIERS:
        cleaned = cleaned.replace(modifier, "")
    return cleaned


class FeedbackRating(StrEnum):
    """A student's rating of a tutor reply.

    Values match the spec's vocabulary (`positive` / `negative`); the absence of
    a rating is reported as `none` at the API boundary rather than stored, so
    "not yet rated" and "rated neutral" can't be confused.
    """

    POSITIVE = "positive"
    NEGATIVE = "negative"

    @classmethod
    def from_text(cls, text: str) -> "FeedbackRating | None":
        token = _normalise(text)
        if token in _POSITIVE_TOKENS:
            return cls.POSITIVE
        if token in _NEGATIVE_TOKENS:
            return cls.NEGATIVE
        return None


# Reported instead of null when a reply carries no rating (spec §4).
NO_FEEDBACK = "none"
