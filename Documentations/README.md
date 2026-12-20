# AgentVerse — Documentation Index

Low-Level Design for the AgentVerse agent library.

| Doc | Contents |
|---|---|
| [01-overview.md](01-overview.md) | Vision, scope, principles, glossary |
| [02-architecture.md](02-architecture.md) | Layers, request flow, module map |
| [03-design-patterns.md](03-design-patterns.md) | Catalog of patterns used and why |
| [04-agentic-templates.md](04-agentic-templates.md) | ReAct, Plan-Execute, Reflexion, Multi-Agent, etc. |
| [05-api-design.md](05-api-design.md) | Public Python API + REST surface |
| [06-data-models.md](06-data-models.md) | Core entities, config schema, state machine |
| [adr/](adr/) | Architecture Decision Records |
| [07-agent-builder.md](07-agent-builder.md) | Unified configurable `AgentVerseBuilder` — every knob documented |
| [08-swarm-harness.md](08-swarm-harness.md) | Swarm concepts: YAML, policies, budgets, mailbox, supervisor |
| [09-hyperflow-framework.md](09-hyperflow-framework.md) | Map of all ported `Agents/*` framework modules |
| [10-optional-domain-packs.md](10-optional-domain-packs.md) | External deps (`Usecases`, `DataAnalytics`) + heavy extras |

The companion code skeleton lives in `Agents/` (+ `Services/`, `Workflows/`,
`API/`, `Webserver/`, `Databases/`). Key packages carry their own README.
