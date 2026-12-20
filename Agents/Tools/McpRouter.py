from __future__ import annotations

from typing import Any

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput

_RUNTIME_KEY = "mcp_runtime_clients"


def _clients(ctx: ToolContext) -> dict:
    return ctx.state.extra.setdefault(_RUNTIME_KEY, {})


def _risk_for(args: dict) -> Risk:
    return {"list": Risk.READ, "disconnect": Risk.WORKSPACE_WRITE}.get(
        str(args.get("action", "")).lower(), Risk.EXTERNAL)


def mcp(ctx: ToolContext, action: str, server: str | None = None,
        tool: str | None = None, arguments: dict | None = None,
        command: str | None = None, args: list[str] | None = None,
        env: dict[str, str] | None = None) -> ToolOutput:
    """Manage MCP server connections at runtime: connect, list_tools, call, disconnect, list.

    Args:
        action: One of connect, list, list_tools, call, disconnect.
        server: MCP server name (for list_tools/call/disconnect).
        tool: Tool name on the server for action=call.
        arguments: Arguments dict for action=call.
        command: Executable for action=connect (e.g. npx, python, node).
        args: Argument list for action=connect.
        env: Optional environment overrides for action=connect.
    """
    act = (action or "").strip().lower()
    clients = _clients(ctx)

    if act == "list":
        lines = []
        for name, client in clients.items():
            try:
                tools = [t.get("name", "?") for t in client.list_tools()]
            except Exception:
                tools = ["<unavailable>"]
            lines.append(f"- {name}: {len(tools)} tools ({', '.join(tools[:12])}{'...' if len(tools) > 12 else ''})")
        return ToolOutput("\n".join(lines) if lines else "(no runtime MCP connections)")

    if act == "connect":
        name = (server or "").strip()
        if not name:
            raise ToolError("server name required for connect")
        if name in clients:
            return ToolOutput(f"{name} already connected")
        if not command:
            raise ToolError("command required for connect")
        from Agents.MCP.client import McpClient
        argv = [command] + [str(a) for a in (args or [])]
        client = McpClient(argv, name=name, env=env)
        client.initialize()
        clients[name] = client
        try:
            n = len(client.list_tools())
        except Exception:
            n = -1
        return ToolOutput(f"connected {name} ({n} tools)")

    if act == "disconnect":
        name = (server or "").strip()
        client = clients.pop(name, None)
        if client is None:
            raise ToolError(f"no runtime connection named {name!r}")
        try:
            client.close()
        except Exception:
            pass
        return ToolOutput(f"disconnected {name}")

    if act == "list_tools":
        name = (server or "").strip()
        client = clients.get(name)
        if client is None:
            raise ToolError(f"no runtime connection named {name!r}; use action=connect or action=list")
        tools = client.list_tools()
        return ToolOutput("\n".join(
            f"- {t.get('name')}: {str(t.get('description', ''))[:120]}"
            for t in tools) or "(no tools)")

    if act == "call":
        name = (server or "").strip()
        client = clients.get(name)
        if client is None:
            raise ToolError(f"no runtime connection named {name!r}")
        if not tool:
            raise ToolError("tool name required for call")
        result = client.call_tool(str(tool), arguments or {})
        return ToolOutput(str(result)[:50000])

    raise ToolError(f"unknown action {act!r}; expected connect, list, "
                    "list_tools, call, disconnect")


def register_mcp_router_tools(registry) -> None:
    registry.register(mcp, name="mcp", risk=_risk_for)
