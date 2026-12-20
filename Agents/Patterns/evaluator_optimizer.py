"""Evaluator-Optimizer — generate ↔ critique loop until threshold.

Best for: drafting, translation, code-gen with a rubric.
Lighter than Reflexion (no episodic memory requirement).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class EvaluatorOptimizerConfig:
    max_rounds: int = 3
    threshold: float = 0.85
    rubric: str = """Score 0..1 on: correctness, completeness, clarity.
Return JSON {"score": float, "feedback": str}."""
    generator_prompt: str | None = None
    evaluator_prompt: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class RubricEvaluator:
    """Single LLM call returning score + feedback."""

    def __init__(self, llm: Any, rubric: str) -> None: ...
    async def evaluate(self, task: str, candidate: str) -> tuple[float, str]: ...


class EvaluatorOptimizerPattern(AgenticPattern):
    name = "evaluator_optimizer"
    description = "Iterative generate/evaluate until quality threshold"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = EvaluatorOptimizerConfig(**(config or {}))

    async def step(self, ctx: PatternContext) -> bool:
        """ctx.state tracks: round, best_candidate, best_score.
        Keeps the best-scoring candidate across rounds.
        """
        ...
