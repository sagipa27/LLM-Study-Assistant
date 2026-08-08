"""A model asked for short answers will sometimes overrun. Raising on that loses
the reply entirely, which is worse than delivering a clipped one."""

from app.domain.shared.message_body import MAX_LENGTH, MessageBody


def test_short_text_is_unchanged():
    assert MessageBody.truncated("Photosynthesis converts light to sugar.").text == (
        "Photosynthesis converts light to sugar."
    )


def test_over_long_text_is_clipped_instead_of_raising():
    body = MessageBody.truncated("x" * (MAX_LENGTH + 500))
    assert len(body.text) <= MAX_LENGTH


def test_clipping_prefers_a_word_boundary():
    text = ("word " * 500).strip()
    body = MessageBody.truncated(text)
    assert len(body.text) <= MAX_LENGTH
    assert body.text.endswith("…")
    assert "wor…" not in body.text  # not cut mid-word


def test_exactly_at_the_limit_is_untouched():
    body = MessageBody.truncated("y" * MAX_LENGTH)
    assert body.text == "y" * MAX_LENGTH


def test_strict_constructor_still_rejects_over_long_text():
    """Truncation is opt-in for generated content; inbound messages keep the
    strict rule so a malformed payload is still caught."""
    import pytest

    with pytest.raises(ValueError):
        MessageBody("z" * (MAX_LENGTH + 1))
