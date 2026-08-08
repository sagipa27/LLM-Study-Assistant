from app.application.ports.llm_client import Completion, PromptMessage
from app.infrastructure.observability import increment, timed


class MockLlmClient:
    """Deterministic canned responses — no external calls. Default in dev and tests."""

    async def generate(self, messages: list[PromptMessage]) -> Completion:
        with timed("llm_latency_seconds"):
            last_user = next(
                (m.content for m in reversed(messages) if m.role == "user"), None
            )
            text = (
                f"Mock reply to: {last_user}" if last_user else "Hello! How can I help you today?"
            )
        increment("llm_calls_total")
        return Completion(text=text, model="mock-llm", tokens=len(text.split()))
