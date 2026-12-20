"""Reflexion — generate → evaluate → reflect → retry.

Best for: quality-critical outputs (drafts, translations, code).
Reflections persist to episodic memory so future runs learn.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class ReflexionConfig:
    max_reflections: int = 3
    pass_threshold: float = 0.8
    evaluator_prompt: str | None = None       # rubric for scoring
    critic_prompt: str | None = None          # generates the critique
    memory_namespace: str = "reflections"
    extra: dict[str, Any] = field(default_factory=dict)


class Evaluator:
    """Scores a candidate output against a rubric."""

    def __init__(self, llm: Any, rubric: str | None = None) -> None: ...
    async def evaluate(self, task: str, output: str) -> tuple[float, str]:
        """Returns (score 0..1, reasoning)."""
        ...


class Critic:
    """Produces actionable reflection text fed back to the actor."""

    def __init__(self, llm: Any, prompt: str | None = None) -> None: ...
    async def critique(self, task: str, output: str, score: float) -> str: ...


class ReflexionPattern(AgenticPattern):
    name = "reflexion"
    description = "Self-critique loop with episodic memory"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = ReflexionConfig(**(config or {}))

    async def step(self, ctx: PatternContext) -> bool:
        """Phase stored in ctx.state['phase']:
        'generate' → 'evaluate' → 'critique' → back to 'generate' or done.
        """
        ...
