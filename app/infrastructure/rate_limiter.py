import time
from collections import deque

_WINDOW_SECONDS = 60.0
# Sweep periodically rather than on every call: eviction is O(keys), and doing it
# per-request would make the limiter itself the bottleneck under the exact load
# it exists to shed.
_SWEEP_INTERVAL_SECONDS = 60.0


class InMemoryRateLimiter:
    """Sliding-window limiter (a deque of hit timestamps) per key.

    Keys are attacker-controlled (phone numbers, client IPs), so entries are
    swept once their window has fully expired — without that, the dict grows
    without bound for the lifetime of the process and becomes a slow memory
    exhaustion vector.

    In-process only: fine for a single instance, but a multi-instance deployment
    needs this backed by shared state (e.g. Redis) or each replica enforces its
    own separate quota.
    """

    def __init__(self, max_per_minute: int) -> None:
        self._max_per_minute = max_per_minute
        self._hits: dict[str, deque[float]] = {}
        self._last_sweep = time.monotonic()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        self._maybe_sweep(now)

        window_start = now - _WINDOW_SECONDS
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] < window_start:
            hits.popleft()

        if len(hits) >= self._max_per_minute:
            return False

        hits.append(now)
        return True

    def _maybe_sweep(self, now: float) -> None:
        if now - self._last_sweep < _SWEEP_INTERVAL_SECONDS:
            return
        self._last_sweep = now
        window_start = now - _WINDOW_SECONDS
        stale = [
            key
            for key, hits in self._hits.items()
            if not hits or hits[-1] < window_start
        ]
        for key in stale:
            del self._hits[key]

    @property
    def tracked_keys(self) -> int:
        """Exposed for tests and monitoring — this is the number that must stay
        bounded over time."""
        return len(self._hits)
