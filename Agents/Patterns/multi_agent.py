"""MultiAgent — shared-state agent team with hand-off protocol.

Agents declare roles (manager, specialist, reviewer). Hand-offs are
explicit transfers of control via a shared blackboard in state.
Built on AgentRuntime instances — not a separate loop.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from Agents.Patterns.base import AgenticPattern, PatternContext, PatternResult


@dataclass
class AgentRole:
    name: str
    agent: Any                            # BaseAgent | AgentSpec
    can_hand_to: list[str] = field(default_factory=list)
    system_overlay: str | None = None     # role-specific prompt addition


@dataclass
class MultiAgentConfig:
    max_handoffs: int = 10
    max_iterations: int = 20
    blackboard_namespace: str = "team"
    consensus_required: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


class Blackboard:
    """Shared state all agents can read/write (namespaced memory)."""

    def __init__(self, namespace: str, memory: Any) -> None: ...
    async def post(self, key: str, value: Any, author: str) -> None: ...
    async def read(self, key: str) -> Any: ...
    async def snapshot(self) -> dict[str, Any]: ...


class MultiAgentPattern(AgenticPattern):
    name = "multi_agent"
    description = "Role-based agent team with explicit hand-offs"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = MultiAgentConfig(**(config or {}))
        self.roles: dict[str, AgentRole] = {}

    def add_role(self, role: AgentRole) -> None: ...

    async def step(self, ctx: PatternContext) -> bool:
        """Each step = one agent turn. Control passes on HANDOFF events
        validated against can_hand_to rules. Blackboard persists context.
        """
        ...
