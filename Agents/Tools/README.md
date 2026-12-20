# agentverse/tools

Everything the LLM can invoke. Users register tools; the library guards calls.

| File | Contents |
|---|---|
| `tool.py` | `Tool` base + `ToolSpec` (JSON schema for the LLM), `ToolCall`/`ToolResult` (Command objects), factories `from_function`/`from_http`/`from_mcp`, concrete `HttpApiTool` + `PythonFunctionTool`. |
| `registry.py` | `ToolRegistry` — name → Tool; `specs()` feeds provider function-calling. |
| `executor.py` | `ToolExecutor` — guarded pipeline: policy → validation → timeout → retry → circuit breaker → audit. `ToolPolicy` (`AllowAllPolicy`, `AllowListPolicy`), `CircuitBreaker`. |

Cross-cutting decorators planned: `RetryingToolExecutor`,
`CachingToolExecutor`, `GuardedToolExecutor` (wrap any executor).

Sources of tools: python functions, HTTP endpoints, MCP servers
(via `mcp/bridge.py`), workflow nodes, skills.
