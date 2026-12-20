"""AgentVerse facade â€” the single public entry point (Facade pattern).

Hides Container + registries + builders. This is what users import:

    from Agents import AgentVerse
    av = AgentVerse.from_config("agentverse.yaml")
    agent = await av.create_agent({...})
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from Agents.Core.agent_builder import AgentBuilder
from Agents.Core.config import AgentConfig
from Agents.Core.container import Container
from Agents.Core.runtime import BaseAgent, AgentRuntime
from Workflows.Core.builder import WorkflowBuilder
from Workflows.Core.engine import WorkflowEngine

if TYPE_CHECKING:
    from Agents.Core.state import WorkflowState
    from Workflows.Core.graph import WorkflowGraph


class AgentVerse:
    """Composition root facade. One instance per process/tenant."""

    def __init__(self, container: Container | None = None) -> None:
        self.container = container or Container()
        self.workflows = WorkflowEngine(self.container,
                                        checkpoints=self.container.checkpoints)

    # ---- factories ----------------------------------------------------------
    @classmethod
    def from_config(cls, path: str) -> "AgentVerse":
        """Load agentverse.yaml â†’ wired container â†’ facade."""
        return cls(Container.from_config_file(path))

    @classmethod
    def in_memory(cls) -> "AgentVerse":
        """Zero-config instance for tests/notebooks (mock providers)."""
        ...

    # ---- agents ---------------------------------------------------------------
    async def create_agent(self, config: AgentConfig | dict[str, Any]) -> BaseAgent:
        """Build an agent from declarative config."""
        cfg = config if isinstance(config, AgentConfig) else AgentConfig.model_validate(config)
        spec = await AgentBuilder(cfg, self.container).build()
        return BaseAgent(AgentRuntime(spec, bus=self.container.events,
                                      checkpoints=self.container.checkpoints))

    def agent_builder(self, config: AgentConfig | dict[str, Any]) -> AgentBuilder:
        """Escape hatch: fluent customization before build()."""
        ...

    # ---- workflows -------------------------------------------------------------
    def workflow(self, workflow_id: str, name: str | None = None) -> WorkflowBuilder:
        """Start a fluent workflow graph."""
        return WorkflowBuilder(workflow_id, name)

    async def run_workflow(
        self, graph: "WorkflowGraph", input_data: dict[str, Any] | None = None
    ) -> "WorkflowState":
        return await self.workflows.run(graph, input_data)

    async def resume_workflow(self, run_id: str,
                              input_data: dict[str, Any] | None = None) -> "WorkflowState":
        return await self.workflows.resume(run_id, input_data)

    # ---- registries (passthrough for advanced users) ----------------------------
    @property
    def tools(self): return self.container.tools
    @property
    def skills(self): return self.container.skills
    @property
    def prompts(self): return self.container.prompts
    @property
    def patterns(self): return self.container.patterns
    @property
    def vectordb(self): return self.container.vectordb
    @property
    def mcp(self): return self.container.mcp
    @property
    def llm(self): return self.container.llm
