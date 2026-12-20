# agentverse/memory

Library-owned memory subsystem. Users pick backends by config key;
implementations live here.

| File | Contents |
|---|---|
| `memory.py` | `BaseMemory` port; `MemoryRecord`; short-term (`ConversationBuffer`, `SlidingWindowMemory`, `SummaryMemory` decorator); `LongTermMemory`, `EpisodicMemory`, `SemanticMemory`. |
| `factory.py` | `MemoryFactory` — resolves `MemoryConfig` keys into live memory objects; wires semantic recall to embedder/vector store when RAG is configured. |

Design notes:
- `SummaryMemory` is a Decorator: wraps another memory and compresses
  old turns via LLM when over token threshold.
- `EpisodicMemory` stores trajectories/reflections for Reflexion and
  "what happened before" recall.
- All memories are namespaced (`MemoryConfig.namespace`) so agents and
  tenants don't collide.
