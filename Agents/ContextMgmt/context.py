"""Context window management — decides what fits in the LLM window.

Pipeline of Chain-of-Responsibility processors (see 03-design-patterns):
    estimate → [prune | summarize | slide] → validate → emit ContextPrepared
"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

from Agents.Core.config import ContextConfig


class ContextBudget(BaseModel):
    max_tokens: int
    reserve_output: int
    used_tokens: int = 0

    @property
    def available(self) -> int:
        return self.max_tokens - self.reserve_output - self.used_tokens


@runtime_checkable
class ContextProcessor(Protocol):
    """One stage of the context pipeline. May shrink/transform messages."""

    name: str

    async def process(
        self, messages: list[dict[str, Any]], budget: ContextBudget
    ) -> list[dict[str, Any]]: ...


class PruneProcessor:
    """Drop oldest/low-value messages until under budget."""

    name = "prune"

    async def process(self, messages, budget): ...


class SummarizeProcessor:
    """Compress older history into a summary message via LLM."""

    name = "summarize"

    async def process(self, messages, budget): ...


class SlidingWindowProcessor:
    """Keep only the last N tokens of history."""

    name = "sliding"

    async def process(self, messages, budget): ...


class ContextWindowManager:
    """Builds the ordered processor pipeline from ContextConfig.strategy
    and applies it before every LLM call."""

    def __init__(self, config: ContextConfig, llm: Any = None) -> None:
        self.config = config
        self.llm = llm
        self._processors: list[ContextProcessor] = []

    def _build_pipeline(self) -> None:
        strategy_map = {
            "prune": PruneProcessor,
            "summarize": SummarizeProcessor,
            "sliding": SlidingWindowProcessor,
        }
        self._processors = [strategy_map[self.config.strategy]()]

    async def prepare(
        self, messages: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], ContextBudget]:
        """Return (fitted_messages, budget). Emits observability hooks."""
        ...

    @staticmethod
    def estimate_tokens(messages: list[dict[str, Any]]) -> int:
        """Cheap heuristic tokenizer (~4 chars/token) unless tiktoken wired."""
        ...
