# 03 — Design Patterns Catalog

Every pattern below is used somewhere in the codebase. The skeleton shows
where.

## Creational

| Pattern | Where | Why |
|---|---|---|
| **Abstract Factory** | `llm/factory.py` `LLMProviderFactory`, `vectordb/factory.py` | Build providers/stores from config strings (`"openai"`, `"qdrant"`, ...) without the user importing adapters. |
| **Factory Method** | `memory/factory.py`, `rag/factory.py` | Same idea per capability: `create_memory(cfg)` → right impl. |
| **Builder** | `core/agent_builder.py`, `workflows/builder.py`, `prompts/builder.py` | Step-wise assembly of complex objects (`AgentSpec`, `WorkflowGraph`, `PromptTemplate`). Fluent API. |
| **Prototype** | `skills/registry.py` | Skills are cloned per-agent so per-instance state doesn't leak. |
| **Singleton (scoped)** | `core/container.py` registries | One registry per process; instances resolved once. |

## Structural

| Pattern | Where | Why |
|---|---|---|
| **Adapter** | `vectordb/adapters/*`, `mcp/bridge.py`, `tools/http_tool.py` | Wrap third-party APIs (Chroma, Pinecone, MCP servers, REST) behind our `VectorStore`/`Tool` interfaces. |
| **Facade** | `agentverse/facade.py` `AgentVerse` | One entry point: `av.create_agent(...)`, `av.load_workflow(...)` hides ~10 subsystems. |
| **Decorator** | `tools/executor.py` (`RetryingTool`, `CachingTool`, `GuardedTool`), `llm/router.py` | Layer cross-cutting behavior (retry, cache, policy, circuit-breaker) around any tool/provider without changing its code. |
| **Proxy** | `llm/caching_provider.py`, `memory/cache.py` | Cache LLM responses & memory reads; identical interface. |
| **Composite** | `workflows/graph.py` (`SubWorkflowNode`, parallel groups) | Treat sub-workflows/groups as a single node. |
| **Bridge** | `mcp/bridge.py` | Decouple MCP protocol objects from internal `Tool` abstraction in both directions. |

## Behavioral

| Pattern | Where | Why |
|---|---|---|
| **Strategy** | `patterns/*` (each agentic pattern is a strategy), `retriever` strategies, `chunker` strategies, `context` strategies | Swap control loops / retrieval / chunking algorithms per agent. |
| **Template Method** | `patterns/base.py` `AgenticPattern.run()` | Fixed skeleton (prepare → loop → finalize); subclasses implement `step()`/`should_continue()`. |
| **Chain of Responsibility** | `core/context_pipeline.py` (context processors), `tools/policy.py` (policy chain) | Ordered processors: summarize → prune → validate → emit. Each decides pass/modify. |
| **Mediator** | `core/event_bus.py` | All components talk via events; nobody holds direct references to observers. |
| **Observer** | `observability/*`, `core/events.py` | Tracers/metrics/loggers subscribe to `AgentEvent`s. |
| **Command** | `tools/executor.py`, workflow `Action` nodes | Tool calls and node actions encapsulated as executable command objects (enables undo-log, replay, audit). |
| **State** | `core/state_machine.py`, workflow node states | Explicit states + transitions; enables checkpointing and guards. |
| **Iterator** | `llm/streaming.py`, `patterns/*` event streams | Uniform `AsyncIterator` for token/tool/state events. |
| **Memento** | `core/checkpoint.py` | Snapshot `WorkflowState` for resume/replay/human-gate. |
| **Circuit Breaker** | `tools/executor.py`, `llm/router.py` | Stop hammering failing tools/providers; half-open probe recovery. |
| **Registry** | `skills`, `patterns`, `prompts`, `tools` registries | Name → factory lookup; powers `"use pattern: react"` config strings. |

## Agentic-specific patterns (control loops)

Documented in full in [04-agentic-templates.md](04-agentic-templates.md):
ReAct, Plan-and-Execute, Reflexion, Routing, Orchestrator-Workers,
Evaluator-Optimizer, Tool-Calling, Multi-Agent debate/hand-off.

## Concurrency patterns

- **Fan-out/Fan-in** — parallel workflow nodes, parallel retrievers.
- **Producer-Consumer** — event bus → tracer/metrics/log sinks.
- **Actor-lite** — each `AgentRuntime` instance is isolated; shared
  state only through the state store + event bus (no shared mutable memory).
