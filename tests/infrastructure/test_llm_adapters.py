import httpx

from app.application.ports.llm_client import PromptMessage
from app.infrastructure.llm.mock_client import MockLlmClient
from app.infrastructure.llm.openai_client import FALLBACK_REPLY_TEXT, OpenAiLlmClient


async def test_mock_client_echoes_last_user_message():
    client = MockLlmClient()
    completion = await client.generate(
        [
            PromptMessage(role="system", content="Be helpful."),
            PromptMessage(role="user", content="What's up?"),
        ]
    )
    assert "What's up?" in completion.text
    assert completion.model == "mock-llm"


async def test_mock_client_handles_no_user_message():
    client = MockLlmClient()
    completion = await client.generate([PromptMessage(role="system", content="Be helpful.")])
    assert completion.text


async def test_openai_client_returns_completion_on_success():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "gpt-4o-mini",
                "choices": [{"message": {"content": "Hi there!"}}],
                "usage": {"total_tokens": 12},
            },
        )

    transport = httpx.MockTransport(handler)
    http_client = httpx.AsyncClient(transport=transport, base_url="https://api.openai.com/v1")
    client = OpenAiLlmClient(
        api_key="test-key",
        model="gpt-4o-mini",
        timeout_seconds=5.0,
        max_retries=2,
        http_client=http_client,
    )

    completion = await client.generate([PromptMessage(role="user", content="Hello")])

    assert completion.text == "Hi there!"
    assert completion.tokens == 12


async def test_openai_client_falls_back_after_exhausting_retries():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(500, json={"error": "boom"})

    transport = httpx.MockTransport(handler)
    http_client = httpx.AsyncClient(transport=transport, base_url="https://api.openai.com/v1")
    client = OpenAiLlmClient(
        api_key="test-key",
        model="gpt-4o-mini",
        timeout_seconds=5.0,
        max_retries=2,
        http_client=http_client,
    )

    completion = await client.generate([PromptMessage(role="user", content="Hello")])

    assert completion.text == FALLBACK_REPLY_TEXT
    assert calls["count"] == 3  # initial attempt + 2 retries
