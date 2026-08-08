from app.application.ports.llm_client import LlmClient
from app.infrastructure.llm.mock_client import MockLlmClient
from app.infrastructure.llm.openai_client import OpenAiLlmClient
from app.settings import Settings


def build_llm_client(settings: Settings) -> LlmClient:
    """The tutor. Capped so a verbose answer isn't billed and waited on in full
    only to be clipped to SMS length afterwards."""
    if settings.llm_provider == "openai":
        if not settings.openai_api_key:
            raise RuntimeError("LLM_PROVIDER=openai requires OPENAI_API_KEY to be set")
        return OpenAiLlmClient(
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            max_tokens=settings.openai_max_reply_tokens,
        )
    return MockLlmClient()


def build_moderation_llm_client(settings: Settings) -> LlmClient:
    """The topic classifier — a separate client, not the tutor's.

    It answers with a single label, so it runs on a cheap model at temperature 0
    with a handful of tokens. Sharing the tutor's client would mean paying its
    model price and generation budget for a one-word answer, on every inbound
    message, and would leave classification non-deterministic.
    """
    if settings.llm_provider == "openai":
        if not settings.openai_api_key:
            raise RuntimeError("LLM_PROVIDER=openai requires OPENAI_API_KEY to be set")
        return OpenAiLlmClient(
            api_key=settings.openai_api_key,
            model=settings.openai_moderation_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            max_tokens=4,
            temperature=0.0,
        )
    return MockLlmClient()
