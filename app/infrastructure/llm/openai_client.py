import asyncio
import logging

import httpx

from app.application.ports.llm_client import Completion, PromptMessage
from app.infrastructure.observability import increment, timed

logger = logging.getLogger(__name__)

FALLBACK_REPLY_TEXT = "Sorry, I'm having trouble responding right now. Please try again shortly."


class OpenAiLlmClient:
    """Chat-completions adapter.

    `max_tokens` and `temperature` are explicit rather than left to the API
    defaults, because the two callers want opposite things: the tutor wants a
    short, varied answer, while the topic classifier wants one deterministic
    word and should never be billed for — or made to wait on — a long
    generation it will discard.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float,
        max_retries: int,
        max_tokens: int | None = None,
        temperature: float | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._model = model
        self._max_retries = max_retries
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._client = http_client or httpx.AsyncClient(
            base_url="https://api.openai.com/v1",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_seconds,
        )

    async def generate(self, messages: list[PromptMessage]) -> Completion:
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        if self._max_tokens is not None:
            payload["max_tokens"] = self._max_tokens
        if self._temperature is not None:
            payload["temperature"] = self._temperature

        last_error: Exception | None = None
        with timed("llm_latency_seconds"):
            for attempt in range(self._max_retries + 1):
                try:
                    response = await self._client.post("/chat/completions", json=payload)
                    response.raise_for_status()
                    data = response.json()
                    text: str = data["choices"][0]["message"]["content"]
                    usage = data.get("usage", {})
                    increment("llm_calls_total")
                    return Completion(
                        text=text,
                        model=data.get("model", self._model),
                        tokens=usage.get("total_tokens", 0),
                    )
                except (httpx.HTTPError, KeyError, IndexError) as exc:
                    last_error = exc
                    if attempt < self._max_retries:
                        await asyncio.sleep(2**attempt)

        increment("llm_failures_total")
        logger.error(
            "OpenAI call failed after %d attempt(s): %s", self._max_retries + 1, last_error
        )
        return Completion(text=FALLBACK_REPLY_TEXT, model="fallback", tokens=0)

    async def aclose(self) -> None:
        await self._client.aclose()
