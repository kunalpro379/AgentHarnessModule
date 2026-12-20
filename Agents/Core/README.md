# agentverse/core

Runtime heart of the framework. Everything an agent *is* and *does* per run.

| File | Contents |
|---|---|
| `config.py` | `AgentConfig` + `MemoryConfig`/`RAGConfig`/`ContextConfig`/`GuardrailConfig`/`MCPAttachment` — the declarative user surface (pydantic). |
| `agent.py` | `AgentSpec` — resolved runtime form of config (live objects, not keys). |
| `runtime.py` | `AgentRuntime` (Template Method: prepare → pattern.run → finalize) and `BaseAgent` (user-facing handle: run/stream/recall/remember/reset). |
| `agent_builder.py` | `AgentBuilder` — Builder pattern; `AgentConfig` → `AgentSpec` via registries. |
| `container.py` | `Container` — DI composition root holding all registries + shared services. |
| `context.py` | `ContextWindowManager` + `ContextProcessor`s (prune/summarize/sliding) — Chain of Responsibility. |
| `state.py` | `WorkflowState`, `AgentState`, `Checkpoint` (Memento), `StateMachine`, `CheckpointStore` port. |
| `events.py` | `AgentEvent` + `EventBus` — Mediator/Observer backbone; every component emits events here. |

Key flow: `AgentVerse.create_agent(cfg)` → `AgentBuilder.build()` →
`AgentSpec` → `AgentRuntime(spec).run(input)`.
