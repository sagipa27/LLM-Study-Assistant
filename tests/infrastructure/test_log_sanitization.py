from app.infrastructure.observability import sanitize_for_log


def test_escapes_newlines_and_carriage_returns():
    injected = "Hello\n2026-01-01 ERROR [correlation_id=-] fake: forged log line"
    sanitized = sanitize_for_log(injected)
    assert "\n" not in sanitized
    assert "\\n" in sanitized


def test_escapes_tabs():
    assert "\t" not in sanitize_for_log("a\tb")


def test_truncates_overly_long_input():
    sanitized = sanitize_for_log("x" * 1000)
    assert len(sanitized) < 1000
    assert sanitized.endswith("...(truncated)")


def test_leaves_normal_text_unchanged():
    assert sanitize_for_log("Hello there!") == "Hello there!"
