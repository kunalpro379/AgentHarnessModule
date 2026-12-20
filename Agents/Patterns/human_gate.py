"""HumanGate — pattern decorator for human-in-the-loop.

Wraps ANY pattern: at configured checkpoints the run pauses, emits
HumanInputRequired, persists a checkpoint, and resumes on approval.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class HumanGateConfig:
    checkpoints: list[str] = field(default_factory=lambda: ["pre_tool", "final"])
    input_schema: dict[str, Any] = field(default_factory=dict)
    timeout_s: float | None = None
    on_reject: str = "abort"               # abort | retry | escalate
    extra: dict[str, Any] = field(default_factory=dict)


class HumanGatePattern(AgenticPattern):
    """Decorator: `HumanGatePattern(inner=ReactPattern(...), config=...)`."""

    name = "human_gate"
    description = "Pause-for-approval wrapper around any pattern"

    def __init__(
        self,
        inner: AgenticPattern,
        config: dict[str, Any] | None = None,
        approve_fn: Callable[[dict], bool] | None = None,
    ) -> None:
        self.inner = inner
        self.config = HumanGateConfig(**(config or {}))
        self.approve_fn = approve_fn

    async def step(self, ctx: PatternContext) -> bool:
        """Delegates to inner.step(); intercepts at checkpoint boundaries."""
        ...
