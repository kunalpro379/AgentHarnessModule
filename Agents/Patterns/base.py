"""AgenticPattern — the control-loop contract (Strategy + Template Method).

Every pattern in this package implements this ABC. Patterns contain ONLY
the reasoning loop; all I/O goes through PatternContext so they stay
provider-agnostic and fully observable.

Template Method skeleton in `run()`:
    prepare → loop { step → should_continue? } → finalize
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, AsyncIterator

from Agents.Core.events import AgentEvent

if TYPE_CHECKING:
    from Agents.LLM.provider import LLMProvider
    from Services.Memory.memory import BaseMemory
    from Services.RAG.Pipeline.pipeline import RAGPipeline
    from Agents.Tools.executor import ToolExecutor


@dataclass
class PatternContext:
    """Everything a pattern needs — injected, never constructed inside."""

    run_id: str
    agent_name: str
    llm: "LLMProvider"
    tools: "ToolExecutor | None"
    memory: dict[str, "BaseMemory"]
    rag: "RAGPipeline | None"
    messages: list[dict[str, Any]] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)   # pattern scratchpad
    max_iterations: int = 10
    bus: Any | None = None                                 # EventBus

    # helpers patterns call (implemented by runtime):
    async def llm_call(self, messages: list[dict], **kw: Any) -> Any: ...
    async def call_tool(self, name: str, args: dict) -> Any: ...
    async def recall_memory(self, query: str, k: int = 5) -> list[Any]: ...
    async def retrieve(self, query: str) -> str: ...
    async def emit(self, event: AgentEvent) -> None: ...


@dataclass
class PatternResult:
    output: Any
    iterations: int = 0
    tool_calls: int = 0
    finished_reason: str = "completed"   # completed | max_iter | error | paused
    usage: dict[str, Any] = field(default_factory=dict)


class AgenticPattern(ABC):
    """Base class. Subclasses: ReactPattern, PlanExecutePattern, ..."""

    name: str = "base"
    description: str = ""

    # ---- Template Method -------------------------------------------------
    async def run(self, ctx: PatternContext) -> PatternResult:
        """Fixed skeleton — do not override; override the hooks."""
        ...

    # ---- hooks subclasses implement --------------------------------------
    @abstractmethod
    async def step(self, ctx: PatternContext) -> bool:
        """One iteration of the control loop. Return False to stop."""
        ...

    async def should_continue(self, ctx: PatternContext) -> bool:
        return ctx.state.get("iteration", 0) < ctx.max_iterations

    async def finalize(self, ctx: PatternContext) -> PatternResult:
        """Produce PatternResult + write-back memory."""
        ...

    async def stream(self, ctx: PatternContext) -> AsyncIterator[AgentEvent]:
        """Optional streaming variant; default wraps run() events."""
        ...
        yield  # pragma: no cover
