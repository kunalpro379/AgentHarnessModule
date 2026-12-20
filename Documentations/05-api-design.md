# 05 — API Design

Two surfaces: **Python SDK** (primary) and **REST API** (thin wrapper).

## Python SDK

### Facade

```python
from agentverse import AgentVerse

av = AgentVerse.from_config("agentverse.yaml")   # DI + registries wired

agent = av.create_agent(AgentConfig(
    name="support-bot",
    pattern="react",                    # resolved via PatternRegistry
    model="gpt-4o-mini",                # resolved via ModelRouter
    memory={"short_term": "buffer", "long_term": "sqlite+vec"},
    rag={"vector_store": "qdrant", "collection": "kb"},
    tools=["lookup_order", "create_ticket"],
    mcps=["github"],
    prompt="prompts/support_v2.j2",
    context={"max_tokens": 8000, "strategy": "summarize"},
))

result = await agent.run("Where is my order #4412?")
async for event in agent.stream("..."): ...   # token/tool/state events
```

### Workflow API

```python
wf = av.workflow("order-flow") \
    .add_node(AgentNode("triage", agent=triage_agent)) \
    .add_node(ToolNode("fetch_order", tool="lookup_order")) \
    .add_node(HumanNode("approve_refund")) \
    .add_edge("triage", "fetch_order", when=lambda s: s.intent == "status") \
    .add_edge("fetch_order", "approve_refund") \
    .add_edge("approve_refund", END)

await av.run_workflow(wf, input={"order_id": "4412"})
```

### Registration APIs (what "configurable" means concretely)

```python
av.tools.register(Tool.from_function(fn, schema=...))       # python fn
av.tools.register(HttpApiTool("GET", "https://api.x.com/..."))
av.mcp.attach("filesystem", transport="stdio")              # MCP client
av.mcp.expose(av.tools.get("lookup_order"))                  # as MCP server
av.skills.register(Skill.from_dir("./skills/refund"))       # skill pack
av.prompts.register("support_v2", PromptTemplate(...))       # jinja-ish
av.vectordb.register("my_store", CustomVectorStore(...))     # adapter
```

## REST API (`agentverse.api`)

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/agents` | Create agent from config JSON |
| GET/PATCH/DELETE | `/v1/agents/{id}` | Manage agents |
| POST | `/v1/agents/{id}/run` | Run, returns events (SSE) |
| POST | `/v1/workflows` | Create workflow graph |
| POST | `/v1/workflows/{id}/run` | Execute workflow |
| GET | `/v1/workflows/{id}/state` | Inspect checkpointed state |
| POST | `/v1/workflows/{id}/resume` | Resume after human gate/crash |
| GET/POST | `/v1/skills` | List/register skills |
| GET/POST | `/v1/mcp/servers` | Attach/detach MCP servers |
| POST | `/v1/rag/ingest` | Ingest docs into vector store |
| GET | `/v1/observability/traces/{id}` | Fetch trace |

Auth: API-key header → `principal` injected into policy checks
(tool allow-lists can be per-principal).

## Event stream contract

`agent.run()` / `workflow.run()` return `AsyncIterator[AgentEvent]`:

```
RunStarted → ContextPrepared → MemoryRecalled → Retrieved
  → LlmRequest → LlmResponse (streamed tokens as TokenEvents)
  → ThoughtEvent/ActionEvent/ObservationEvent   (pattern-dependent)
  → ToolCall → ToolResult
  → StateTransition → NodeCompleted
  → RunCompleted | RunFailed | HumanInputRequired
```

SSE endpoint streams the same events as JSON.
