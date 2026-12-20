"""Chain — sequential pipeline of steps, output feeds the next.

No branching, no tools required (though steps may use them).
Each step is a prompt template or callable producing a state variable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class ChainStep:
    name: str
    prompt: str | None = None            # template with {var} placeholders
    fn: Callable[[dict], Any] | None = None
    output_var: str = "output"
    pass_context: bool = True             # receive accumulated state


@dataclass
class ChainConfig:
    max_iterations: int = 1
    stop_on_error: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


class ChainPattern(AgenticPattern):
    name = "chain"
    description = "Sequential prompt/function pipeline"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = ChainConfig(**(config or {}))
        self.steps: list[ChainStep] = []

    def add_step(self, step: ChainStep) -> None: ...

    async def step(self, ctx: PatternContext) -> bool:
        """Executes remaining steps in order; each writes ctx.state[output_var]."""
        ...
