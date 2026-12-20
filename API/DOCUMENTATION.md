# AgentVerse REST API — Documentation

Base URL: `/v1` · Format: JSON · Streaming: SSE (`text/event-stream`)

Auth (planned): API-key → principal → per-tool policy checks.

## Agents

| Method | Path | Description |
|---|---|---|
| POST | `/v1/agents` | Create agent from declarative config (`CreateAgentRequest`) |
| GET | `/v1/agents/{agent_id}` | Get agent details |
| POST | `/v1/agents/{agent_id}/run` | Run agent (`RunAgentRequest`) |
| POST | `/v1/agents/{agent_id}/run/stream` | Run agent with SSE text, tool, and orchestration events; optional `mode` is `team` or `direct` (defaults to `direct`) |

## Workflows

| Method | Path | Description |
|---|---|---|
| GET | `/v1/workflows` | List discovered workflows, triggers, tags, and execution mode |
| POST | `/v1/workflows` | Create workflow from graph dict (`CreateWorkflowRequest`) |
| POST | `/v1/workflows/{wf_id}/run` | Run workflow (`RunWorkflowRequest`) |
| GET | `/v1/workflows/{wf_id}/runs/{run_id}/state` | Get run state |
| POST | `/v1/workflows/{wf_id}/runs/{run_id}/resume` | Resume from checkpoint/HITL (`ResumeRequest`) |

## Skills

| Method | Path | Description |
|---|---|---|
| GET | `/v1/skills` | List registered skills (`SkillSummary`) |
| POST | `/v1/skills` | Register a skill |

## MCP

| Method | Path | Description |
|---|---|---|
| GET | `/v1/mcp/servers` | List attached MCP servers |
| POST | `/v1/mcp/servers` | Attach MCP server (`MCPServerRequest`) |
| DELETE | `/v1/mcp/servers/{name}` | Detach MCP server |

## RAG

| Method | Path | Description |
|---|---|---|
| POST | `/v1/rag/ingest` | Ingest source into collection (`IngestRequest`) |
| POST | `/v1/rag/query` | Query the RAG pipeline |

## Observability

| Method | Path | Description |
|---|---|---|
| GET | `/v1/observability/traces/{trace_id}` | Fetch trace by id |

## Health

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness probe → `{"status": "ok"}` |

## Run locally

```powershell
uvicorn Webserver.server:create_app --factory
```

Schemas live in `API/schemas.py`; route registration in `API/routes.py`.
