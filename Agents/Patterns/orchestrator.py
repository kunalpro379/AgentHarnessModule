"""Orchestrator-Workers — decompose → fan-out → synthesize.

Best for: research, multi-source aggregation, parallel subtasks.
Workers are agent specs sharing a namespace; results merge via
synthesis prompt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class WorkerSpec:
    name: str
    agent: Any                            # BaseAgent | AgentSpec | callable
    task_template: str = "{subtask}"       # how worker input is formed


@dataclass
class OrchestratorConfig:
    max_iterations: int = 5
    worker_pool: int = 4                   # concurrency cap
    synthesis_prompt: str | None = None
    decomposition_schema: dict | None = None
    merge_strategy: str = "synthesize"     # synthesize | concat | vote
    extra: dict[str, Any] = field(default_factory=dict)


class Decomposer:
    """Breaks the goal into subtasks (LLM call, structured output)."""

    def __init__(self, llm: Any, schema: dict | None = None) -> None: ...
    async def decompose(self, goal: str, context: dict) -> list[dict]: ...


class Synthesizer:
    """Merges worker outputs into the final answer."""

    def __init__(self, llm: Any, prompt: str | None = None) -> None: ...
    async def synthesize(self, goal: str, results: list[dict]) -> str: ...


class OrchestratorPattern(AgenticPattern):
    name = "orchestrator"
    description = "Fan-out workers + synthesis (research-style)"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = OrchestratorConfig(**(config or {}))
        self.workers: list[WorkerSpec] = []

    def add_worker(self, worker: WorkerSpec) -> None: ...

    async def step(self, ctx: PatternContext) -> bool:
        """Phases: decompose → dispatch_workers (gather) → synthesize → done.
        Worker failures are isolated: one bad worker doesn't fail the run.
        """
        ...
