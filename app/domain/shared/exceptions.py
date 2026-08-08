class DomainError(Exception):
    """Base class for domain invariant violations."""


class ConversationOptedOutError(DomainError):
    """Raised when attempting to send an outbound message to an opted-out conversation."""
