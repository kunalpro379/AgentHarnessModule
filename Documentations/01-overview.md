# 01 — Overview

## Vision

AgentVerse is a **library-owned / user-configured** agent framework.

- **We (the library) own**: LLM provider abstraction, memory subsystems,
  RAG pipeline, vector DB adapters, context-window management, observability,
  security guardrails, and the agentic pattern templates.
- **The user owns**: workflow graphs, state machines, prompt templates,
  tool registration, MCP attachments, REST/GraphQL API connectors, and
  per-agent configuration. Everything is declarative where possible.

Goal: a user should be able to go from "I have a use-case" to "running
agent" by writing config + prompts, not by re-implementing memory/RAG/
context plumbing.

## Design principles

1. **Program to interfaces, not implementations.** Every swappable
   subsystem (LLM, vector store, memory, retriever, tool executor) is a
   `Protocol`/`ABC`. Adapters plug in via registries.
2. **Configuration over code.** `AgentConfig` (dataclass + JSON/YAML
   serializable) drives wiring. The DI container resolves dependencies.
3. **Composable patterns.** Agentic behaviors (ReAct, Plan-Execute,
   Reflexion, ...) are pluggable *patterns* a workflow node can adopt.
4. **Observable by default.** Every LLM call, tool call, retrieval and
   state transition emits events; tracing/metrics/logging are subscribers.
5. **Fail-safe tools.** All tool/MCP/API calls go through policy checks,
   timeouts, retries and circuit breakers.
6. **Serializable state.** Any agent can be checkpointed and resumed
   (crash recovery, human-in-the-loop, long-running workflows).

## Glossary

| Term | Meaning |
|---|---|
| **Agent** | A configured reasoning loop bound to a pattern, an LLM, memory and tools. |
| **Workflow** | A directed graph of nodes (agent calls, tool calls, transforms, human gates). |
| **State** | Named snapshot of workflow variables + agent memory pointers; transitions are explicit. |
| **Pattern** | A reusable agentic control loop (ReAct, Plan-Execute, ...). |
| **Skill** | A packaged capability (prompt + tools + policy) registered in the SkillsRegistry. |
| **Tool** | A callable unit (function, class, HTTP endpoint) exposed to the LLM. |
| **MCP** | Model Context Protocol server — external tool/resource provider. |
| **RAG** | Retrieval-Augmented Generation pipeline (chunk → embed → store → retrieve → rerank → stuff). |
| **Context manager** | Decides what fits in the LLM context window (summarization, pruning, compaction). |
