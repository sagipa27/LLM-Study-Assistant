from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True, slots=True)
class PromptMessage:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True, slots=True)
class Completion:
    text: str
    model: str
    tokens: int


class LlmClient(Protocol):
    async def generate(self, messages: list[PromptMessage]) -> Completion: ...
