"""MCPBridge — Adapter between MCP protocol objects and internal Tools.

Direction 1 (attach): MCP server tool → `Tool` → ToolRegistry.
Direction 2 (expose): our `Tool` → MCP server endpoint → external clients.
"""
from __future__ import annotations

from typing import Any

from Agents.Tools.tool import Tool, ToolSpec


class MCPBridge:
    """Stateless translator; one per MCPClient."""

    # ---- inbound: MCP tool → internal Tool -------------------------------
    @staticmethod
    def to_tool(mcp_tool: Any, client: Any, server_name: str) -> Tool:
        """Wrap a remote MCP tool so ToolExecutor can call it like any tool.

        The resulting Tool.run() delegates to client.call_tool().
        """
        ...

    # ---- outbound: internal Tool → MCP server ----------------------------
    class ExposedToolServer:
        """Serves selected registry tools over MCP protocol.

        Lets external MCP clients use our tools — e.g. expose
        `lookup_order` so a Claude Desktop client can call it.
        """

        def __init__(self, registry: Any, transport: str = "stdio") -> None: ...

        def expose(self, tool_keys: list[str]) -> None:
            """Whitelist which registry tools are served."""
            ...

        async def serve_stdio(self) -> None: ...
        async def serve_http(self, host: str, port: int) -> None: ...

    # ---- schema conversion -------------------------------------------------
    @staticmethod
    def mcp_schema_to_tool_spec(schema: dict[str, Any]) -> ToolSpec: ...
    @staticmethod
    def tool_spec_to_mcp_schema(spec: ToolSpec) -> dict[str, Any]: ...
