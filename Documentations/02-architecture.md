# 02 — Architecture

## Layered architecture

```
┌─────────────────────────────────────────────────────────────┐
│ API layer        agentverse.api  (FastAPI/REST, SDK helpers) │
├─────────────────────────────────────────────────────────────┤
│ Composition      workflows + patterns  (user-facing graphs) │
│                  skills registry, prompt registry           │
├─────────────────────────────────────────────────────────────┤
│ Runtime          core: AgentRuntime, Orchestrator,          │
│                  ContextManager, StateMachine, EventBus,    │
│                  DI container, checkpointing                │
├─────────────────────────────────────────────────────────────┤
│ Capabilities     memory · rag · vectordb · tools · mcp ·    │
│                  prompts · llm providers                    │
├─────────────────────────────────────────────────────────────┤
│ Infrastructure  observability (trace/metrics/logs),         │
│                  config loaders, serialization              │
└─────────────────────────────────────────────────────────────┘
```

Dependency rule: **upper layers depend on lower layers only.**
Capabilities depend on infrastructure + protocols; runtime depends on
capabilities via the DI container; composition depends on runtime.

## Request flow (happy path)

```
User input
   │
   ▼
WorkflowEngine.run(workflow, input)
   │  resolves entry node
   ▼
WorkflowNode (type=AGENT)
   │  builds AgentSpec from node config
   ▼
AgentRuntime.run(agent_spec, input)
   │  1. ContextManager.prepare()      → fits window (summary/prune)
   │  2. Memory.recall()               → relevant long-term + episodic
   │  3. RAGPipeline.retrieve()        → grounded context chunks
   │  4. PromptBuilder.render()        → final messages
   │  5. pattern.run()                 → control loop (ReAct etc.)
   │       └─ LLMProvider.generate()   ← ModelRouter picks model,
   │            ToolExecutor.call()       fallback/circuit-breaker
   │  6. Memory.write()                → persist turn
   │  7. Events emitted at every step  → tracing/metrics
   ▼
Node output → next node (edge condition on state) → ... → END
```

## Module map

| Package | Responsibility | Key abstractions |
|---|---|---|
| `agentverse.core` | Runtime, config, context, state, events, DI | `BaseAgent`, `AgentRuntime`, `ContextWindowManager`, `WorkflowState` |
| `agentverse.memory` | Short/long/episodic/semantic memory | `BaseMemory`, `ConversationBuffer`, `SummarizationMemory` |
| `agentverse.rag` | Ingestion + retrieval pipeline | `RAGPipeline`, `Chunker`, `Retriever`, `Reranker` |
| `agentverse.vectordb` | Vector store adapters | `VectorStore` ABC, `VectorRecord`, adapters |
| `agentverse.tools` | Tool abstraction + registry + executor | `Tool` ABC, `ToolRegistry`, `ToolExecutor` |
| `agentverse.mcp` | MCP client/server bridge | `MCPClient`, `MCPServer`, `MCPBridge` |
| `agentverse.skills` | Skill packaging + registry | `Skill`, `SkillsRegistry`, `SkillLoader` |
| `agentverse.prompts` | Prompt templates + builder | `PromptTemplate`, `PromptRegistry`, `PromptBuilder` |
| `agentverse.workflows` | Graph engine + node types | `WorkflowGraph`, `WorkflowEngine`, `WorkflowNode` |
| `agentverse.patterns` | Agentic control-loop templates | `AgenticPattern` ABC, `PatternRegistry` |
| `agentverse.llm` | Provider abstraction + routing | `LLMProvider`, `ModelRouter`, `LLMResponse` |
| `agentverse.observability` | Tracing, metrics, logging | `Tracer`, `Metrics`, `AgentLogger` |
| `agentverse.api` | REST surface + schemas | FastAPI routers, Pydantic schemas |

## Cross-cutting concerns

- **Serialization**: all state/config/entities are pydantic/dataclass
  based → JSON round-trippable → checkpoint/resume works.
- **Async-first**: every I/O boundary is `async`; sync wrappers provided
  for scripts.
- **Backpressure**: streaming via `AsyncIterator[AgentEvent]`; consumers
  may cancel → checkpoint saved.
