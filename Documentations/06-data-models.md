# 06 — Data Models

All models are pydantic v2 (or dataclasses). Everything JSON-serializable.

## Core config

```python
class AgentConfig(BaseModel):
    name: str
    pattern: str = "react"                    # key into PatternRegistry
    model: str = "default"                    # key into ModelRouter
    system_prompt: str | PromptRef
    memory: MemoryConfig                     # see below
    rag: RAGConfig | None
    tools: list[str | ToolSpec]
    mcps: list[MCPAttachment]
    skills: list[str]
    context: ContextConfig
    guardrails: GuardrailConfig
    max_iterations: int = 10
    timeout_s: float = 120
```

```python
class MemoryConfig(BaseModel):
    short_term: str = "buffer"                # buffer | summary | window
    long_term: str | None = None              # sqlite | pgvector | none
    episodic: bool = True                     # reflection/critique store
    namespace: str = "default"

class RAGConfig(BaseModel):
    vector_store: str                         # qdrant | chroma | pgvector | ...
    collection: str
    chunker: str = "recursive"                # recursive | fixed | semantic
    embedder: str = "default"
    top_k: int = 5
    rerank: bool = False
    filters: dict[str, Any] = {}

class ContextConfig(BaseModel):
    max_tokens: int = 8000
    strategy: str = "prune"                   # prune | summarize | sliding
    reserve_output: int = 1024
```

## Runtime entities

- `WorkflowState` — `{run_id, workflow_id, node_id, variables: dict, cursor, checkpoint_seq, status}`
- `AgentState` — messages window, memory handles, iteration counter, pattern scratchpad
- `Checkpoint` — serialized `WorkflowState` + `AgentState` + timestamp + parent checkpoint (Memento chain for replay)
- `ToolCall` / `ToolResult` — `{tool, args, call_id, latency_ms, ok, error?, audit_meta}`
- `RetrievalResult` — `{doc_id, text, score, metadata, source}`
- `AgentEvent` — discriminated union over all event types (see 05-api-design)

## State machine (workflow node lifecycle)

```
PENDING → RUNNING → SUCCEEDED
                  ↘ FAILED → (retry) → RUNNING
                  ↘ WAITING_HUMAN → APPROVED/REJECTED → RUNNING/SUCCEEDED/FAILED
                  ↘ SKIPPED (edge condition false)
```

Transitions guarded by `StateMachine.can_transition()`; every transition
emits `StateTransition` event + persists checkpoint.

## Persistence layout (conceptual)

| Store | Contents |
|---|---|
| SQLite/PG (state DB) | workflows, runs, checkpoints, agent configs, audit log |
| Vector DB | embeddings + doc metadata for RAG |
| Memory backend | short-term buffers (per session), long-term facts, episodic reflections |
| Object store (optional) | raw ingested documents, large tool payloads |
