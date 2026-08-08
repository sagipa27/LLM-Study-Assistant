import pytest

from app.domain.shared.message_body import MessageBody


def test_rejects_empty_body():
    with pytest.raises(ValueError):
        MessageBody("")
    with pytest.raises(ValueError):
        MessageBody("   ")


def test_rejects_too_long_body():
    with pytest.raises(ValueError):
        MessageBody("x" * 1601)


def test_single_segment_for_short_message():
    assert MessageBody("Hello there").segment_count == 1
    assert MessageBody("x" * 160).segment_count == 1


def test_multiple_segments_for_long_message():
    assert MessageBody("x" * 161).segment_count == 2
    assert MessageBody("x" * 306).segment_count == 2
    assert MessageBody("x" * 307).segment_count == 3


@pytest.mark.parametrize("keyword", ["STOP", "stop", " Stop ", "unsubscribe", "CANCEL"])
def test_detects_stop_keywords(keyword):
    assert MessageBody(keyword).is_stop_keyword


def test_non_stop_keyword_is_not_flagged():
    assert not MessageBody("Hello there").is_stop_keyword


@pytest.mark.parametrize("keyword", ["HELP", "help", "Info"])
def test_detects_help_keywords(keyword):
    assert MessageBody(keyword).is_help_keyword
