from app.infrastructure.rate_limiter import InMemoryRateLimiter


def test_allows_up_to_the_limit():
    limiter = InMemoryRateLimiter(max_per_minute=3)
    assert limiter.allow("+15551234567")
    assert limiter.allow("+15551234567")
    assert limiter.allow("+15551234567")
    assert not limiter.allow("+15551234567")


def test_limits_are_independent_per_key():
    limiter = InMemoryRateLimiter(max_per_minute=1)
    assert limiter.allow("+15551111111")
    assert limiter.allow("+15552222222")
    assert not limiter.allow("+15551111111")
