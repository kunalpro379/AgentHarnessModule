# AgentVerse

![AgentVerse Architecture](Documentations/Diagram1.png)

A configurable agentic framework. The library owns the hard parts — memory, RAG,
vector DBs, context management, LLM routing — while users compose workflows,
states, prompts, tools, MCP servers and API connectors on top.

## Layout

| Path | Purpose |
|---|---|
| `Agents/` | Agent-side framework: `Core`, `LLM`, `MCP`, `Patterns`, `Prompts`, `Tools`, `ContextMgmt`, `Observability` + scaffolded subsystems |
| `Services/` | External/integration services: `RAG` (Domain, Evaluation, Ingestion, Pipeline, Retrieval), `Memory`, `Skills`, `Clients` |
| `Databases/` | `VectorDB`, `SQLite`, `MongoDB` |
| `Webserver/` | HTTP server (`server.py`) + `Controller`, `Middleware`, `Models`, `Platform`, `Repository`, `Routes`, `Services` |
| `API/` | Route registration (`routes.py`), schemas, endpoint docs (`DOCUMENTATION.md`) |
| `Workflows/` | Workflow graph engine (nodes, edges, builder, engine) |
| `Frontend/` | React app (placeholder) |
| `Documentations/` | Full LLD: architecture, patterns, templates, API design |

Public entry point: `from Agents import AgentVerse`

## Quick mental model

```
User defines:   Workflow + States + Prompt templates + Tools + MCPs + APIs
Library provides: Memory, RAG/VectorDB, Context management, LLM router,
                  Patterns (ReAct, Plan-Execute, ...), Skills registry, Observability
```

## Status

LLD stage — the packages contain interfaces and class signatures only,
no runtime implementation yet.

## RAG Architecture

![RAG Architecture](Documentations/Diagram3.jpg)
