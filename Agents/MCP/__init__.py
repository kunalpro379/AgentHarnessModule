"""MCP integrations: stdio client, server registry, metadata, bridges.

`McpClient` is the stdio JSON-RPC client; `MCPClient` is kept as an alias
for callers that used the older spelling.
"""
from Agents.MCP.client import McpClient
from Agents.MCP.bridge import MCPBridge
from Agents.MCP.Registry import McpRegistry, McpToolSource
from Agents.MCP.Meta import meta_for_tool, meta_for_server, register as register_mcp_meta
from Agents.MCP.Servers import (
    argv_for,
    connect_server,
    connect_servers,
    connect_servers_parallel,
    load_server_configs,
    register_into_tools,
)

MCPClient = McpClient  # alias

__all__ = [
    "MCPClient",
    "MCPBridge",
    "McpClient",
    "McpRegistry",
    "McpToolSource",
    "argv_for",
    "connect_server",
    "connect_servers",
    "connect_servers_parallel",
    "load_server_configs",
    "register_into_tools",
    "meta_for_tool",
    "meta_for_server",
    "register_mcp_meta",
]
