class ConcurrencyConflictError(Exception):
    """Raised by a repository when the aggregate being saved was modified by
    someone else since it was loaded (optimistic-locking violation). The caller
    should reload and re-evaluate its decision rather than blindly retrying the
    write — the state it based that decision on is stale."""


class DuplicateMessageError(Exception):
    """Raised when persisting a message whose provider_message_id already exists.
    Concurrent delivery of the same provider webhook is expected (providers retry),
    so callers treat this as "already handled", not as a failure."""
