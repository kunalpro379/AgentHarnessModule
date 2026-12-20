"""Tool abstraction — everything the LLM can invoke is a Tool.

Sources: python functions, classes, HTTP APIs, MCP servers, workflow nodes.
All funnel through ToolExecutor which applies policy → timeout → retry →
circuit-breaker → audit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, Field


class ToolSpec(BaseModel):
    """JSON-schema-ish description shown to the LLM."""

    name: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=dict)  # JSON schema
    returns: dict[str, Any] | None = None


@dataclass
class ToolCall:
    """Command object: one invocation (enables audit/replay)."""

    tool: str
    args: dict[str, Any]
    call_id: str
    agent: str | None = None
    run_id: str | None = None


@dataclass
class ToolResult:
    call_id: str
    ok: bool
    output: Any = None
    error: str | None = None
    latency_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


class Tool:
    """A callable capability. Subclass or use `Tool.from_function`."""

    spec: ToolSpec

    async def run(self, args: dict[str, Any]) -> Any:
        """Execute and return a JSON-serializable result."""
        ...

    # ---- alternate constructors (factories) ------------------------------
    @classmethod
    def from_function(
        cls, fn: Callable, *, name: str | None = None,
        description: str = "", schema: dict | None = None
    ) -> "Tool":
        """Wrap a python callable; schema auto-derived or supplied."""
        ...

    @classmethod
    def from_http(
        cls, method: str, url: str, *, name: str | None = None,
        headers: dict[str, str] | None = None,
        params_schema: dict | None = None,
        auth: Any | None = None,
    ) -> "Tool":
        """Wrap a REST endpoint as a tool (see builtin/http_api_tool.py)."""
        ...

    @classmethod
    def from_mcp(cls, mcp_tool: Any, bridge: Any) -> "Tool":
        """Wrap an MCP-server tool (see mcp/bridge.py)."""
        ...

    def to_openai_schema(self) -> dict[str, Any]:
        """Render ToolSpec in provider function-calling format."""
        ...


class HttpApiTool(Tool):
    """Concrete Tool for REST/GraphQL connectors (Adapter pattern)."""

    def __init__(self, method: str, url: str, headers: dict | None = None,
                 auth: Any | None = None) -> None: ...


class PythonFunctionTool(Tool):
    """Concrete Tool wrapping a python callable with schema validation."""

    def __init__(self, fn: Callable, spec: ToolSpec) -> None: ...
