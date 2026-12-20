"""ToolCalling — single-shot structured function calls, no reasoning trace.

Fastest pattern; best for simple action tasks. Supports both
provider-native function calling and prompt-based JSON mode.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class ToolCallingConfig:
    max_iterations: int = 5            # multi-turn tool loop cap
    parallel_calls: bool = True
    response_format: str = "auto"      # auto | text | json | tool_calls
    force_tool_after: int = 3          # nudge model to call tools after N turns
    extra: dict[str, Any] = field(default_factory=dict)


class ToolCallingPattern(AgenticPattern):
    name = "tool_calling"
    description = "Direct function-calling loop (no CoT)"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = ToolCallingConfig(**(config or {}))

    async def step(self, ctx: PatternContext) -> bool:
        """LLM returns tool_calls → execute (parallel ok) → feed results →
        repeat until model returns final content or max_iterations."""
        ...
