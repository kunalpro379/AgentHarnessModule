"""Routing — classify input, dispatch to a specialist handler.

Best for: intent routing, cost-tiered models, multi-domain assistants.
Handlers are themselves agents/patterns or plain callables.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class Route:
    name: str
    description: str = ""
    target: Any = None                   # agent spec key | callable | pattern key
    examples: list[str] = field(default_factory=list)


@dataclass
class RoutingConfig:
    max_iterations: int = 1
    classifier_prompt: str | None = None
    confidence_threshold: float = 0.0
    default_route: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class Router:
    """LLM-based (or embedding-similarity) classifier."""

    def __init__(self, llm: Any, routes: list[Route], config: RoutingConfig) -> None: ...
    async def classify(self, query: str) -> tuple[str, float]:
        """Returns (route_name, confidence)."""
        ...


class RoutingPattern(AgenticPattern):
    name = "routing"
    description = "Classify-then-dispatch to specialist handlers"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = RoutingConfig(**(config or {}))
        self.routes: list[Route] = []

    def add_route(self, route: Route) -> None: ...

    async def step(self, ctx: PatternContext) -> bool:
        """Single step: classify → dispatch → store result → done."""
        ...
