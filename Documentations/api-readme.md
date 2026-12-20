# agentverse/api

REST API surface — thin FastAPI wrapper over the Python SDK.

| File | Contents |
|---|---|
| `schemas.py` | Pydantic request/response models (agents, workflows, skills, MCP, RAG, traces). |
| `server.py` | `create_app(container)` factory + routers: agents (incl. SSE `/run/stream`), workflows (run/state/resume), skills, mcp, rag, observability, health. |

Run: `uvicorn agentverse.api.server:create_app --factory`

Auth planned: API-key dependency → `principal` → per-tool policy checks.
See `documentation/05-api-design.md` for the full endpoint table.
