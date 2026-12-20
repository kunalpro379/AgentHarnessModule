"""Agent configuration — the primary user-facing declarative surface.

See documentation/06-data-models.md for the schema rationale.
Everything here must stay JSON-serializable for checkpoint/config export.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class MemoryConfig(BaseModel):
    """Selects memory backends by registry key."""

    short_term: Literal["buffer", "summary", "window"] = "buffer"
    short_term_window: int = 20
    long_term: str | None = None          # e.g. "sqlite", "pgvector"
    episodic: bool = True                 # reflection/critique store
    namespace: str = "default"


class RAGConfig(BaseModel):
    vector_store: str                     # registry key: qdrant/chroma/...
    collection: str
    chunker: str = "recursive"
    embedder: str = "default"
    top_k: int = 5
    rerank: bool = False
    filters: dict[str, Any] = Field(default_factory=dict)


class ContextConfig(BaseModel):
    max_tokens: int = 8000
    strategy: Literal["prune", "summarize", "sliding"] = "prune"
    reserve_output: int = 1024


class GuardrailConfig(BaseModel):
    tool_policy: str = "allow_all"        # allow_all | allowlist | denylist
    allowed_tools: list[str] = Field(default_factory=list)
    denied_tools: list[str] = Field(default_factory=list)
    max_cost_usd: float | None = None
    content_filter: bool = True


class MCPAttachment(BaseModel):
    name: str                             # registry key of an MCP server
    transport: Literal["stdio", "sse", "http"] = "stdio"
    url: str | None = None
    args: list[str] = Field(default_factory=list)
    expose_tools: bool = True             # pull server's tools into registry
    allowed_tools: list[str] = Field(default_factory=list)


class AgentConfig(BaseModel):
    """Full declarative description of one agent.

    Resolved by `AgentBuilder` into an `AgentSpec` with live objects.
    """

    name: str
    pattern: str = "react"                # PatternRegistry key
    model: str = "default"                # ModelRouter key/alias
    system_prompt: str | None = None      # inline text or prompt-registry key
    prompt_template: str | None = None    # PromptRegistry key (jinja-ish)
    prompt_vars: dict[str, Any] = Field(default_factory=dict)

    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    rag: RAGConfig | None = None
    context: ContextConfig = Field(default_factory=ContextConfig)
    guardrails: GuardrailConfig = Field(default_factory=GuardrailConfig)

    tools: list[str] = Field(default_factory=list)   # ToolRegistry keys / specs
    mcps: list[MCPAttachment] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)  # SkillsRegistry keys

    max_iterations: int = 10
    timeout_s: float = 120.0
    metadata: dict[str, Any] = Field(default_factory=dict)
