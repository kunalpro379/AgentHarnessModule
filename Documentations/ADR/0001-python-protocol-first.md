# ADR-0001: Python + Protocol-first abstractions

**Status:** Accepted

All swappable subsystems (LLM, vector store, memory, retriever, chunker,
tool executor) are defined as `typing.Protocol` / ABC. Implementations are
adapters registered by string key in registries; `AgentConfig` references
them by name. This keeps the core dependency-free and lets users swap
backends without touching library code.

## Consequences

- Runtime import of optional deps (qdrant, openai, ...) is deferred to
  adapter modules — `import agentverse` stays light.
- Type checking gives IDE support across adapters.
