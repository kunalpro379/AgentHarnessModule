"""DI container — the registry hub every subsystem plugs into.

Holds singleton registries (patterns, tools, skills, prompts, providers,
vector stores, memory factories, MCP clients) plus shared services
(EventBus, Tracer, Metrics, CheckpointStore).

Usage:
    container = Container()
    container.patterns.register("react", ReactPattern)
    container.tools.register(my_tool)
    spec = await AgentBuilder(cfg, container).build()
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from Agents.Core.events import EventBus

if TYPE_CHECKING:
    from Agents.LLM.router import ModelRouter
    from Agents.MCP.client import MCPClient
    from Services.Memory.factory import MemoryFactory
    from Agents.Observability.logging import AgentLogger
    from Agents.Observability.metrics import Metrics
    from Agents.Observability.tracing import Tracer
    from Agents.Patterns.registry import PatternRegistry
    from Agents.Prompts.registry import PromptRegistry
    from Services.RAG.Pipeline.factory import RAGFactory
    from Services.Skills.registry import SkillsRegistry
    from Agents.Tools.Registry import ToolRegistry
    from Databases.VectorDB.registry import VectorStoreRegistry
    from Agents.Core.state import CheckpointStore
    from Agents.Core.events import EventBus
    from Workflows.Registry.workflow_registry import WorkflowRegistry


class Container:
    """Composition root. Construct once per process (or per tenant)."""

    def __init__(self) -> None:
        self.events = EventBus()
        self.tracer: "Tracer | None" = None
        self.metrics: "Metrics | None" = None
        self.logger: "AgentLogger | None" = None

        # registries are lazy singletons — built on first access via __getattr__
        self._lazy: dict[str, Any] = {}

    def __getattr__(self, name: str) -> Any:
        factories = {
            "patterns": lambda: _import("Agents.Patterns.registry", "PatternRegistry")(),
            "tools": lambda: _import("Agents.Tools.Registry", "ToolRegistry")(),
            "skills": lambda: _import("Services.Skills.registry", "SkillsRegistry")(),
            "prompts": lambda: _import("Agents.Prompts.registry", "PromptRegistry")(),
            "llm": lambda: _import("Agents.LLM.router", "ModelRouter")({}),
            "vectordb": lambda: _import("Databases.VectorDB.registry", "VectorStoreRegistry")(),
            "memory_factory": lambda: _import("Services.Memory.factory", "MemoryFactory")(self),
            "rag_factory": lambda: _import("Services.RAG.Pipeline.factory", "RAGFactory")(self),
            "mcp": lambda: _import("Agents.MCP.Registry", "McpRegistry")(),
            "workflows": lambda: _import("Workflows.Registry.workflow_registry", "WorkflowRegistry")(),
            "checkpoints": lambda: _import("Agents.Core.state", "CheckpointStore")(),
        }
        if name in factories:
            if name not in self._lazy:
                self._lazy[name] = factories[name]()
            return self._lazy[name]
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")

    def resolve(self, key: str, kind: str) -> Any:
        """Generic `kind:key` lookup used by config strings."""
        registry = getattr(self, kind, None)
        if registry is None or not hasattr(registry, "get"):
            raise KeyError(f"no registry for kind '{kind}'")
        return registry.get(key)

    @classmethod
    def from_config_file(cls, path: str) -> "Container":
        """Load agentverse.yaml: providers, stores, defaults, policies."""
        container = cls()
        container._config_path = path
        return container


def _import(module: str, name: str):
    import importlib
    return getattr(importlib.import_module(module), name)
