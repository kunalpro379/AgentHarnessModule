"""LLMProvider port — every model backend implements this.

Adapters: openai, anthropic, gemini, azure-openai, ollama, bedrock,
litellm-proxy, mock (testing). Registered in LLMProviderFactory.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Protocol


@dataclass
class LLMRequest:
    messages: list[dict[str, Any]]
    model: str | None = None
    temperature: float = 0.7
    max_tokens: int | None = None
    tools: list[dict[str, Any]] | None = None       # function schemas
    tool_choice: str | dict | None = None
    response_format: dict | None = None             # json mode etc.
    stream: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str = "stop"
    usage: dict[str, int] = field(default_factory=dict)   # prompt/completion/total tokens
    model: str = ""
    raw: Any | None = None


@dataclass
class LLMStreamChunk:
    delta: str = ""
    tool_call_delta: dict | None = None
    finish_reason: str | None = None
    usage: dict[str, int] | None = None


class LLMProvider(Protocol):
    """Port interface for chat-completion providers."""

    name: str
    model: str

    async def generate(self, req: LLMRequest) -> LLMResponse:
        """Non-streaming call."""
        ...

    async def stream(self, req: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        """Token-level streaming."""
        ...
        yield  # pragma: no cover

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Embeddings for RAG/memory. Optional capability."""
        ...

    async def count_tokens(self, messages: list[dict[str, Any]]) -> int:
        """Accurate token count when available; else heuristic."""
        ...

    async def health(self) -> bool: ...
    async def close(self) -> None: ...


# Adapter stubs
class OpenAIProvider: ...
class AnthropicProvider: ...
class GeminiProvider: ...
class OllamaProvider: ...
class AzureOpenAIProvider: ...
class BedrockProvider: ...
class LiteLLMProvider: ...
class MockProvider:
    """Deterministic fake for tests — scriptable responses."""
    name = "mock"
    def __init__(self, script: list[LLMResponse] | None = None) -> None: ...
