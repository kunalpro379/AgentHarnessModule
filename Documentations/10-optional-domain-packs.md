# 10 — Optional domain packs & known external dependencies

A few ported modules were written against **domain packages that are not part
of this repository** (they lived in the original monorepo). They are optional:
everything else imports and runs without them.

## `Usecases.Finance.*`

Finance-domain models/services (`Domain.models`, `Database.connection`,
`Database.repositories`, `Database.seed`, `Security.auth`, `Security.policy_gate`).

Used by (~50 modules):

- `Agents/RAG/**` — Evaluation, Ingestion, Pipeline, Retrieval (the agent-side
  finance RAG; the **generic** RAG pipeline lives in `Services/RAG` and does
  not need this pack)
- `Agents/DataEngine/**` — engine, Extraction, Ingestion, Integration
- `Agents/Tools/DataTools.py`

To use them, provide a `Usecases` package on `sys.path` implementing those
modules, or port your own domain pack and rewrite the imports.

## `Application.DataAnalytics.*`

Analytics contracts/errors/superset client.

Used by:

- `Agents/Tools/AnalyticsTools.py`
- `Agents/Tools/SupersetTools.py`

## Heavy third-party deps (declared as optional extras in `pyproject.toml`)

Some modules import packages like `torch`, `pandas`, `openpyxl`, `sqlglot`,
`fastapi`, `mcp`, `qdrant`/`chromadb`, `openai`, `anthropic`,
`opentelemetry`. Install the matching extra (`api`, `openai`, `anthropic`,
`vector`, `mcp`, `tracing`) or the specific library; modules that need them
fail only when imported.

## `Webserver.HarnessBuilder`

Upstream kept the harness builder next to the web server. A compatibility
shim exists at `Webserver/HarnessBuilder.py` re-exporting
`Agents.HarnessBuilder.build_harness` and the model resolvers, so ported
imports keep working.

## `Agents.MultiAgents.SwarmHarness.environments/*`

Example "world" MCP servers (market, gpt2-adder) — they are **scripts run by
the harness**, not package modules; they expect `environments/mcp.py` helpers
on `sys.path` and the `mcp` SDK. Do not import them as package modules.
