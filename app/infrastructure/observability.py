import contextlib
import contextvars
import logging
import time
from collections import defaultdict

_LOG_SANITIZE_TABLE = {ord("\n"): "\\n", ord("\r"): "\\r", ord("\t"): "\\t"}
_MAX_LOGGED_LENGTH = 200

_correlation_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "correlation_id", default=None
)

_counters: dict[str, int] = defaultdict(int)
_timers_total_seconds: dict[str, float] = defaultdict(float)


class _CorrelationIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = _correlation_id.get() or "-"
        return True


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.addFilter(_CorrelationIdFilter())
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s [correlation_id=%(correlation_id)s] "
            "%(name)s: %(message)s"
        )
    )
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers = [handler]


@contextlib.contextmanager
def correlation_id(value: str):  # type: ignore[no-untyped-def]
    """Binds a correlation id (the conversation's phone number, which is also its
    natural key) to every log record emitted while the block runs — including from
    code running in a different asyncio task, since contexts are copied on creation."""
    token = _correlation_id.set(value)
    try:
        yield
    finally:
        _correlation_id.reset(token)


def sanitize_for_log(text: str) -> str:
    """Neutralizes CR/LF/tab in user-controlled text before it's interpolated into
    a log line, preventing log forging / injection (OWASP A03/A09) — an attacker
    could otherwise craft an SMS body that fakes additional log lines."""
    escaped = text.translate(_LOG_SANITIZE_TABLE)
    if len(escaped) > _MAX_LOGGED_LENGTH:
        escaped = escaped[:_MAX_LOGGED_LENGTH] + "...(truncated)"
    return escaped


def increment(name: str, amount: int = 1) -> None:
    _counters[name] += amount


def observe_seconds(name: str, seconds: float) -> None:
    _timers_total_seconds[name] += seconds
    _counters[f"{name}_count"] += 1


@contextlib.contextmanager
def timed(name: str):  # type: ignore[no-untyped-def]
    start = time.monotonic()
    try:
        yield
    finally:
        observe_seconds(name, time.monotonic() - start)


def snapshot() -> dict[str, float]:
    metrics: dict[str, float] = dict(_counters)
    for name, total in _timers_total_seconds.items():
        count = _counters.get(f"{name}_count", 0)
        metrics[f"{name}_avg_seconds"] = (total / count) if count else 0.0
    return metrics
