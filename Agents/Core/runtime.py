"""AgentRuntime — owns one agent's execution lifecycle.

Implements the Template Method for a run:
    prepare → pattern.run() → finalize

All cross-cutting behavior (events, checkpoints, guardrails, timeouts)
lives here so patterns stay pure control-loops.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, AsyncIterator

from Agents.Core.agent import AgentSpec
from Agents.Core.events import AgentEvent, EventBus

if TYPE_CHECKING:
    from Agents.Observability.tracing import Tracer
    from Agents.Core.state import CheckpointStore


class AgentRuntime:
    """Drives a single AgentSpec through one or more turns."""

    def __init__(
        self,
        spec: AgentSpec,
        bus: EventBus,
        checkpoints: "CheckpointStore | None" = None,
        tracer: "Tracer | None" = None,
    ) -> None:
        self.spec = spec
        self.bus = bus
        self.checkpoints = checkpoints
        self.tracer = tracer

    async def run(self, user_input: str | dict[str, Any]) -> dict[str, Any]:
        """One-shot run. Returns the final result dict."""
        ...

    async def stream(
        self, user_input: str | dict[str, Any]
    ) -> AsyncIterator[AgentEvent]:
        """Run while yielding every AgentEvent (tokens, tool calls, states)."""
        ...
        yield  # pragma: no cover

    async def resume(self, checkpoint_id: str, approval: Any | None = None) -> None:
        """Resume a run paused at a human gate / after crash."""
        ...

    async def _prepare(self, user_input: Any) -> None:
        """Context window prep, memory recall, RAG retrieval."""
        ...

    async def _finalize(self, result: Any) -> None:
        """Memory write-back, usage accounting, final checkpoint."""
        ...


class BaseAgent:
    """User-facing handle returned by `AgentVerse.create_agent()`.

    Thin wrapper over AgentRuntime + AgentSpec; exposes run/stream/
    memory access without leaking internals.
    """

    def __init__(self, runtime: AgentRuntime) -> None:
        self._runtime = runtime

    @property
    def name(self) -> str: ...

    async def run(self, user_input: str | dict[str, Any]) -> dict[str, Any]: ...

    async def stream(
        self, user_input: str | dict[str, Any]
    ) -> AsyncIterator[AgentEvent]: ...

    async def recall(self, query: str, k: int = 5) -> list[Any]: ...

    async def remember(self, fact: str, kind: str = "semantic") -> None: ...

    async def reset(self) -> None:
        """Clear short-term memory (new conversation)."""
        ...
