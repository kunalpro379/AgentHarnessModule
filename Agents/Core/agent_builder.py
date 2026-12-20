"""AgentBuilder — fluent builder that resolves AgentConfig into AgentSpec.

Applies the Builder pattern: each `with_*`/`use_*` step is optional and
order-independent; `build()` wires everything through the container.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from Agents.Core.agent import AgentSpec
from Agents.Core.config import AgentConfig

if TYPE_CHECKING:
    from Agents.Patterns.registry import PatternRegistry
    from Agents.LLM.router import ModelRouter
    from Agents.Tools.Registry import ToolRegistry
    from Services.Skills.registry import SkillsRegistry
    from Agents.Core.container import Container


class AgentBuilder:
    """`AgentVerse.create_agent(cfg)` is sugar over this class."""

    def __init__(self, config: AgentConfig, container: "Container") -> None:
        self.config = config
        self.container = container

    # ---- steps ---------------------------------------------------------
    def with_pattern(self, pattern: str) -> "AgentBuilder":
        """Override the pattern key (e.g. 'react', 'plan_execute')."""
        return self

    def with_model(self, model: str) -> "AgentBuilder":
        """Override model alias / add fallback chain."""
        return self

    def with_tools(self, *tool_keys: str) -> "AgentBuilder":
        """Append tool registry keys to the spec."""
        return self

    def with_skill(self, skill_key: str) -> "AgentBuilder":
        """Attach a skill (prompt + tools + policy bundle)."""
        return self

    def with_memory_namespace(self, ns: str) -> "AgentBuilder":
        return self

    # ---- terminal ------------------------------------------------------
    async def build(self) -> AgentSpec:
        """Resolve registries → live objects → AgentSpec.

        Steps: pattern → llm → memory → rag → tools(+mcp bridge) →
        skills → prompts → context manager.
        """
        ...

    @classmethod
    def from_dict(cls, data: dict[str, Any], container: "Container") -> "AgentBuilder":
        """Build from a plain dict (REST/JSON path)."""
        return cls(AgentConfig.model_validate(data), container)
