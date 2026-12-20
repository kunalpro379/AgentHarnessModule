# 11 — Dynamic Swarms, Self-Creating Agents & Pluggable Ecosystem

## Overview

AgentVerse (Agentसेना) is a **general-purpose multi-agent platform** where:
- Any **Workflow** (`Workflows/` or custom API-plugged definitions) can be attached, enabled, and executed.
- Any **MCP Server** (stdio or HTTP/SSE) can be connected/disconnected live.
- Any **External REST API** can be registered as an API Connector and automatically exposed to agents as callable tools.
- Agents can operate under **12 Multi-Agent Architectures** and dynamically spawn swarms.
- Agents can **create new specialist agents** and **self-improve** existing agents with versioned lessons learned and feedback.
- The **Frontend** reflects everything dynamically from real backend APIs (zero hardcoded analytics personas, datasets, or prompts).

---

## Architecture Diagram

```mermaid
flowchart TB
    UI["Frontend (React / Vite)<br/>Overview · Workspace · Artifacts · Agents &amp; Swarms · Jobs &amp; RAG · Activity · Inline Settings"]
    API["FastAPI Modular Routers (API/routers/)"]
    subgraph Backend["AgentHarnessModule Backend"]
        ARCH["Multi-Agent Architectures<br/>Agents/MultiAgents/Architectures.py"]
        SELF["Self-Creating &amp; Self-Improving Factory<br/>Agents/SelfImproving/factory.py"]
        WF["Pluggable Workflows<br/>Workflows/ + .agents/custom_workflows.json"]
        MCP["MCP Connectors<br/>agentverse.config.json"]
        CONN["External API Connectors<br/>Agents/Tools/ApiConnectors.py"]
        RAG["RAG Indexing Pipeline<br/>API/routers/rag.py"]
        SUG["Dynamic Memory Suggestions<br/>GET /v1/suggestions"]
        TOOLS["Live Harness Tools<br/>GET /v1/tools"]
    end

    UI --> API
    API --> ARCH
    API --> SELF
    API --> WF
    API --> MCP
    API --> CONN
    API --> RAG
    API --> SUG
    API --> TOOLS
    SELF --> ARCH
    CONN --> TOOLS
```

---

## Multi-Agent Architectures (`Agents/MultiAgents/Architectures.py`)

| Architecture ID | Category | Pattern | Best For |
| --- | --- | --- | --- |
| `swarm` | decentralized | Peer-to-peer handoffs + `SharedContext` | Open-ended coding, research, cross-functional work |
| `hierarchical` | centralized | Supervisor delegates to specialists & synthesizes | Complex multi-part projects |
| `sequential` | pipeline | Ordered chain passing prior output forward | Research -> Draft -> Review -> Polish |
| `parallel` | concurrent | Concurrent fan-out + synthesis | Independent analyses & multi-file checks |
| `router` | routing | Scores specialist roles & routes to best fit | Triage & domain routing |
| `debate` | reasoning | Proposer vs. Critic rounds + Judge consensus | Architecture decisions & trade-off analysis |
| `reflection` | quality | Actor -> Critic -> Refiner loop | High-accuracy code, specs, and writing |
| `graph` | orchestration | Directed graph / DAG execution | Branching workflows & deterministic approvals |
| `network` | decentralized | Decentralized A2A / AgentCard mesh | Federated cross-service agents |
| `deep_agents` | autonomous | Recursive planner spawning isolated workers | Large engineering & deep research tasks |
| `pipeline` | pipeline | Structured staged execution | CI/CD, ingestion, automation pipelines |
| `adaptive` | autonomous | Auto-selects the best architecture from task | General-purpose requests |

---

## Self-Creating & Self-Improving Agents (`Agents/SelfImproving/factory.py`)

Persisted at `.agents/custom_agents.json` with:
- `version`, `changelog`, `lessons_learned`, `feedback`
- `architecture`, `tools`, `workflows`, `mcp_servers`, `patterns`
- `scope` (`global` for Admin or `user` for personal agents) and `owner_user_id`

Tools automatically registered onto every built agent harness via `AgentVerseBuilder.build()`:
- `list_multi_agent_architectures` — discover all 12 architectures
- `list_custom_agents` — list saved reusable specialist agents
- `create_agent` — create and persist a new specialist agent
- `improve_agent` — bump version, record lesson learned, evolve prompt/architecture
- `spawn_dynamic_swarm` — launch a swarm using any architecture on demand

---

## Backend API Endpoints

### Swarms & Self-Creating Agents (`/v1/swarms`)
- `GET /v1/swarms/architectures` — list all 12 multi-agent architectures
- `GET /v1/swarms/runs` — list in-process and external `SwarmHarness` runs
- `POST /v1/swarms/run` — dynamically spawn & run a swarm
- `GET /v1/swarms/custom-agents` — list custom agents (scoped to user + global)
- `POST /v1/swarms/custom-agents` — create a custom agent
- `POST /v1/swarms/custom-agents/{agent_id}/improve` — record a lesson & upgrade agent version
- `POST /v1/swarms/custom-agents/{agent_id}/feedback` — record rating & feedback
- `DELETE /v1/swarms/custom-agents/{agent_id}` — delete custom agent

### Pluggable Workflows (`/v1/workflows`)
- `GET /v1/workflows` — list built-in (`Workflows/`) + custom plugged workflows
- `POST /v1/workflows` — plug in a new workflow
- `DELETE /v1/workflows/{wf_id}` — remove a custom workflow
- `GET /v1/workflows/runs` — list workflow execution runs
- `POST /v1/workflows/{wf_id}/run` — execute a workflow via the active agent harness

### MCP & External API Connectors
- `GET /v1/mcp/servers`, `POST /v1/mcp/servers`, `DELETE /v1/mcp/servers/{name}`
- `GET /v1/connectors`, `POST /v1/connectors`, `DELETE /v1/connectors/{id}`, `POST /v1/connectors/{id}/test`

### Tools, Skills, RAG, Jobs & Dynamic Suggestions
- `GET /v1/tools` — real registered tools on the active harness
- `GET /v1/skills`, `POST /v1/skills` — list/create `SKILL.md` skills
- `GET /v1/rag/pipelines`, `POST /v1/rag/ingest`, `POST /v1/rag/query`
- `GET /v1/observability/jobs`, `GET /v1/observability/events`, `GET /v1/observability/traces`
- `GET /v1/suggestions` — dynamic prompt suggestions generated from user memory, threads, custom agents, and workflows

### Lazy On-Demand Prompt & Skill Loaders
Prompts (`.agents/prompts/`) and Skills (`.agents/skills/`) are **never bulk-injected** into the LLM context window. Both the main coordinator and every spawned child agent receive lightweight discovery tools:
- `list_prompt_categories`, `search_prompts`, `load_prompt` ([PromptLoader.py](file:///c:/Users/kunal/OneDrive/文档/Golden%20Projects/AgentHarnessModule/Agents/Prompts/PromptLoader.py))
- `list_skill_categories`, `search_skills`, `load_skill` ([SkillLoader.py](file:///c:/Users/kunal/OneDrive/文档/Golden%20Projects/AgentHarnessModule/Agents/Skills/SkillLoader.py))

HTTP endpoints:
- `GET /v1/prompts/categories`, `GET /v1/prompts`, `GET /v1/prompts/search?q=...`, `GET /v1/prompts/{prompt_id}`
- `GET /v1/skills/categories`, `GET /v1/skills`, `GET /v1/skills/search?q=...`, `GET /v1/skills/{skill_id}`

