# agentverse/mcp

Model Context Protocol integration — attach external servers, expose ours.

| File | Contents |
|---|---|
| `client.py` | `MCPClient` + `MCPServerConfig` — attach/detach servers (stdio, SSE, HTTP), list/call tools, resources, prompts. |
| `bridge.py` | `MCPBridge` — Adapter both directions: MCP tool → internal `Tool` (inbound), our `Tool` → MCP endpoint via `ExposedToolServer` (outbound). |

Usage:
```python
await av.mcp.attach(MCPAttachment(name="filesystem", transport="stdio"))
# tools auto-registered into ToolRegistry (filtered by allowed_tools)
```

`MCPAttachment` lives in `core/config.py`; attach config comes from `AgentConfig.mcps`.
