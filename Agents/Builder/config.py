"""AgentVerse builder configuration — everything is configurable.

One `AgentVerseConfig` describes a complete agent assembly: model, tools,
memory, context, workers, subagents, swarm, design patterns, HITL, workflows
and observability. `AgentVerseBuilder` turns it into a running harness.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class LLMConfig(BaseModel):
    """Which model brain the agent runs on."""

    provider: Literal["auto", "openai", "anthropic", "openrouter", "local", "acp",
                      "nemotron", "nvidia", "azure", "huggingface"] = "auto"
    model: str | None = None
    base_url: str | None = None
    api_key_env: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    fallback_model: str | None = None
    reasoning_effort: Literal["low", "medium", "high"] | None = None


class McpServerSpec(BaseModel):
    """One MCP server attached to the agent (stdio command or http)."""

    name: str
    command: list[str] | None = None
    args: list[str] = []
    env: dict[str, str] = {}
    url: str | None = None  # remote MCP over HTTP, if supported by the client


class ToolConfig(BaseModel):
    """Tool surface: preset + explicit include/exclude + MCP servers."""

    preset: Literal["full", "minimal", "coding", "partner_safe", "default"] = "full"
    include: list[str] = []
    exclude: list[str] = []
    mcp_servers: list[McpServerSpec] = []
    policy: str = "default"  # default | partner_safe | custom name


class MemoryConfig(BaseModel):
    enabled: bool = True
    backend: Literal["engine", "agent_memory", "cognee", "none"] = "engine"
    path: str = ""
    session_id: str = ""


class ContextConfig(BaseModel):
    budget: int = 64000
    manager: Literal["agentic", "default", "off"] = "agentic"
    compact_to: float = 0.8
    keep_recent_turns: int = 6
    max_steps: int | None = None


class WorkerConfig(BaseModel):
    """Background workers the harness may spawn for long/parallel tasks."""

    enabled: bool = True
    max_concurrency: int = 4
    timeout: float | None = None  # seconds; null = no timeout
    max_depth: int = 3
    agent_max_steps: int = 40
    wait_for_completion: bool = True
    wait_timeout: float = 180.0


class SubAgentSpec(BaseModel):
    """One delegable subagent in the roster."""

    id: str
    role: str = ""
    prompt: str = ""
    model: str | None = None
    tools: list[str] = []
    max_steps: int | None = None
    memory: bool = False
    preset: str | None = None


class SwarmSpec(BaseModel):
    """Attach a neural-swarms style swarm harness to this agent build.

    Provide `yaml_path`/`yaml_text` for a hand-written swarm file, or let the
    builder generate one from `subagents`/`agents`/`budget_tokens`.
    """

    enabled: bool = False
    name: str = "agentverse-swarm"
    yaml_path: str | None = None
    yaml_text: str | None = None
    project: str | None = None
    agents: int | None = None  # how many swarm agents to auto-generate
    budget_tokens: int = 400_000
    shared: list[str] = []
    private: bool = False
    model: str | None = None
    effort: Literal["low", "medium", "high"] | None = None
    max_agents: int = 8
    max_total_tokens: int = 2_000_000


class PatternConfig(BaseModel):
    """Design-pattern selection. `all` enables every catalogued pattern;
    a list enables just those; empty disables pattern assistance."""

    mode: Literal["all", "none", "selected"] = "selected"
    names: list[str] = []
    options: dict[str, dict[str, Any]] = {}


class HITLConfig(BaseModel):
    """Human-in-the-loop approval policy."""

    enabled: bool = False
    auto_approve: Literal["read", "workspace_write", "external", "dangerous"] = "workspace_write"
    deny_above: Literal["read", "workspace_write", "external", "dangerous"] = "dangerous"


class OrchestrationConfig(BaseModel):
    preset: str = "full"
    multi_agent: bool = True
    allow_delegate: bool = True
    profile: str = "default"
    sandbox: Literal["local", "docker", "microsandbox", ""] = "local"
    sandbox_image: str = "python:3.12-slim"
    a2a_endpoints: list[str] = []
    checkpoint_on_start: bool = True


class WorkflowBinding(BaseModel):
    """Bind registered Workflows/* flows to this agent build."""

    ids: list[str] = []
    auto_match: bool = True  # let the workflow context builder pick by intent


class ObservabilityConfig(BaseModel):
    tracing: bool = False
    log_path: str | None = None
    event_stream: bool = False


class AgentVerseConfig(BaseModel):
    """The whole agent, in one object."""

    name: str = "agentverse-agent"
    goal: str = ""
    system_prompt: str = ""
    workspace: str = "."

    llm: LLMConfig = LLMConfig()
    tools: ToolConfig = ToolConfig()
    memory: MemoryConfig = MemoryConfig()
    context: ContextConfig = ContextConfig()
    workers: WorkerConfig = WorkerConfig()
    subagents: list[SubAgentSpec] = []
    swarm: SwarmSpec = SwarmSpec()
    patterns: PatternConfig = PatternConfig()
    hitl: HITLConfig = HITLConfig()
    orchestration: OrchestrationConfig = OrchestrationConfig()
    workflows: WorkflowBinding = WorkflowBinding()
    observability: ObservabilityConfig = ObservabilityConfig()

    extra: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentVerseConfig":
        return cls.model_validate(data)

    @classmethod
    def from_yaml(cls, path: str) -> "AgentVerseConfig":
        """Load the whole agent config from one YAML file."""
        import yaml
        from pathlib import Path
        return cls.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def to_yaml(self, path: str) -> None:
        import yaml
        from pathlib import Path
        Path(path).write_text(
            yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True),
            encoding="utf-8")
