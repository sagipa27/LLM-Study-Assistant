"""The tutor and the topic classifier want opposite things from the API, so the
request payloads must differ."""

import httpx

from app.application.ports.llm_client import PromptMessage
from app.infrastructure.llm.factory import build_llm_client, build_moderation_llm_client
from app.settings import Settings


def _settings(**overrides) -> Settings:
    base = {"_env_file": None, "llm_provider": "openai", "openai_api_key": "sk-test"}
    return Settings(**{**base, **overrides})  # type: ignore[arg-type]


def _capturing_client(sink: dict) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        import json

        sink.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o-mini",
                "choices": [{"message": {"content": "ALLOWED"}}],
                "usage": {"total_tokens": 5},
            },
        )

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.openai.com/v1"
    )


async def test_tutor_generation_is_capped():
    """An uncapped completion is billed and waited on in full, even though
    anything past the SMS limit is discarded."""
    from app.infrastructure.llm.openai_client import OpenAiLlmClient

    sent: dict = {}
    client = OpenAiLlmClient(
        api_key="sk-test",
        model="gpt-4o-mini",
        timeout_seconds=5,
        max_retries=0,
        max_tokens=160,
        http_client=_capturing_client(sent),
    )
    await client.generate([PromptMessage(role="user", content="hi")])

    assert sent["max_tokens"] == 160


async def test_classifier_is_cheap_and_deterministic():
    from app.infrastructure.llm.openai_client import OpenAiLlmClient

    sent: dict = {}
    client = OpenAiLlmClient(
        api_key="sk-test",
        model="gpt-4o-mini",
        timeout_seconds=5,
        max_retries=0,
        max_tokens=4,
        temperature=0.0,
        http_client=_capturing_client(sent),
    )
    await client.generate([PromptMessage(role="user", content="hi")])

    assert sent["max_tokens"] == 4, "a one-word label needs no generation budget"
    assert sent["temperature"] == 0.0, "classification must be deterministic"


def test_factories_build_separate_clients_with_different_budgets():
    settings = _settings(openai_model="gpt-4o", openai_moderation_model="gpt-4o-mini")

    tutor = build_llm_client(settings)
    classifier = build_moderation_llm_client(settings)

    assert tutor is not classifier
    assert tutor._model == "gpt-4o"  # type: ignore[attr-defined]
    assert classifier._model == "gpt-4o-mini"  # type: ignore[attr-defined]
    assert classifier._max_tokens < tutor._max_tokens  # type: ignore[attr-defined]


def test_mock_provider_still_used_when_not_openai():
    from app.infrastructure.llm.mock_client import MockLlmClient

    settings = Settings(_env_file=None, llm_provider="mock")  # type: ignore[arg-type]
    assert isinstance(build_moderation_llm_client(settings), MockLlmClient)
