"""ReAct — Thought → Action → Observation loop.

Best for: tool-heavy exploratory tasks, debugging, research.
Events emitted: thought, action, observation per iteration.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class ReactConfig:
    max_iterations: int = 10
    allowed_tools: list[str] | None = None      # None = all registered
    observation_template: str = "Observation: {result}"
    thought_format: str = "Thought: {thought}"
    require_final_answer: bool = True
    parse_mode: str = "xml"                     # xml | json | function_calling
    extra: dict[str, Any] = field(default_factory=dict)


class ReactPattern(AgenticPattern):
    name = "react"
    description = "Interleaved reasoning + tool use loop"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = ReactConfig(**(config or {}))

    async def step(self, ctx: PatternContext) -> bool:
        """1. prompt LLM for Thought/Action
        2. parse action → ctx.call_tool
        3. append Observation to messages
        4. stop when model emits Final Answer
        """
        ...
