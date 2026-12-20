"""Plan-and-Execute — planner decomposes, executor runs steps.

Best for: multi-step tasks with roughly known structure.
Re-plans on step failure when replan_on_failure=True.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class PlanStep:
    id: str
    description: str
    tool: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    status: str = "pending"             # pending | running | done | failed | skipped
    result: Any = None


@dataclass
class PlanExecuteConfig:
    max_iterations: int = 10
    replan_on_failure: bool = True
    parallel_steps: bool = False
    plan_schema: dict[str, Any] | None = None     # JSON schema for plan output
    executor_prompt: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class Planner:
    """LLM call that produces a PlanStep list."""

    def __init__(self, llm: Any, schema: dict | None = None) -> None: ...
    async def plan(self, goal: str, context: dict) -> list[PlanStep]: ...
    async def replan(self, plan: list[PlanStep], failure: dict) -> list[PlanStep]: ...


class Executor:
    """Runs PlanSteps via tools/agents; may run steps in parallel."""

    def __init__(self, ctx: PatternContext) -> None: ...
    async def run_step(self, step: PlanStep) -> PlanStep: ...
    async def run_plan(self, plan: list[PlanStep]) -> list[PlanStep]: ...


class PlanExecutePattern(AgenticPattern):
    name = "plan_execute"
    description = "Plan once, execute steps, re-plan on failure"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = PlanExecuteConfig(**(config or {}))

    async def step(self, ctx: PatternContext) -> bool:
        """State machine inside step():
        'planning' → 'executing' → ('replanning' | 'done')
        """
        ...
