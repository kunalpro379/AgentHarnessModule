"""Memory subsystem — the library-owned layer users configure, not code.

Kinds:
  short_term  — conversation buffer / sliding window / auto-summary
  long_term   — durable facts (sqlite, postgres+pgvector, ...) queried by RAG
  episodic    — reflections, critiques, past trajectories (Reflexion etc.)
  semantic    — entity/fact store

All implement `BaseMemory`. Selection happens via MemoryConfig keys in
AgentConfig; `MemoryFactory` resolves them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


@dataclass
class MemoryRecord:
    id: str | None
    content: str
    kind: str                       # user_msg | assistant_msg | fact | reflection | tool_result
    metadata: dict[str, Any] = field(default_factory=dict)
    score: float | None = None      # relevance score when recalled
    ts: datetime = field(default_factory=datetime.utcnow)


class BaseMemory(Protocol):
    """Port every memory backend implements."""

    name: str

    async def write(self, record: MemoryRecord) -> str:
        """Persist a record; returns its id."""
        ...

    async def recall(
        self, query: str, k: int = 5, filters: dict[str, Any] | None = None
    ) -> list[MemoryRecord]:
        """Semantic/keyword recall ranked by relevance."""
        ...

    async def get_history(self, limit: int = 20) -> list[MemoryRecord]:
        """Ordered recent records (for prompt context)."""
        ...

    async def delete(self, record_id: str) -> None: ...

    async def clear(self) -> None:
        """Wipe this memory's namespace (new conversation)."""
        ...

    async def close(self) -> None: ...


# ---------------------------------------------------------------------------
# Short-term implementations
# ---------------------------------------------------------------------------

class ConversationBuffer:
    """In-memory FIFO buffer with token budget trimming."""

    name = "buffer"

    def __init__(self, window: int = 20, max_tokens: int = 4000) -> None: ...

    async def append(self, role: str, content: str) -> None: ...
    async def get_messages(self) -> list[dict[str, str]]: ...


class SlidingWindowMemory:
    """Keeps last N messages regardless of tokens."""
    name = "window"


class SummaryMemory:
    """Buffer + periodic LLM summarization of older turns.

    Decorator-style: wraps another memory; when token estimate exceeds
    threshold, oldest chunk is summarized into one record.
    """
    name = "summary"

    def __init__(self, inner: BaseMemory, llm: Any, threshold_tokens: int = 3000) -> None: ...


# ---------------------------------------------------------------------------
# Long-term / episodic / semantic
# ---------------------------------------------------------------------------

class LongTermMemory:
    """Durable store. Backends: sqlite, postgres, redis, ...

    `semantic` recall delegates to an embedder + vector store when
    configured; otherwise falls back to keyword/FTS.
    """
    name = "long_term"


class EpisodicMemory:
    """Stores trajectories & reflections keyed by run_id.

    Used by Reflexion pattern and for "what happened last time" recall.
    """
    name = "episodic"

    async def store_trajectory(self, run_id: str, steps: list[dict]) -> str: ...
    async def store_reflection(self, run_id: str, critique: str) -> str: ...
    async def similar_trajectories(self, query: str, k: int = 3) -> list[MemoryRecord]: ...


class SemanticMemory:
    """Fact/entity store: (subject, predicate, object, confidence)."""
    name = "semantic"

    async def add_fact(self, subject: str, predicate: str, obj: str, **meta) -> str: ...
    async def facts_about(self, subject: str) -> list[dict]: ...
