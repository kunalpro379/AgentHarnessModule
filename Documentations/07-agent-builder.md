# 07 — AgentVerse Builder (unified, configurable agent assembly)

`Agents/Builder/` is the single entry point that composes **everything** the
framework can do into one running agent. Every knob is a field on
`AgentVerseConfig` — nothing is hard-coded.

## Mental model

```
AgentVerseConfig (pydantic, all optional)
        │
        ▼
AgentVerseBuilder  ── fluent with_* API ──►  build()
        │
        ├── roster        subagents.py   → harness agent_roster
        ├── patterns      patterns.py    → DesignPatterns catalog (validated + imported)
        ├── swarm         swarm.py       → SwarmHarness launch (yaml or generated)
        ├── workflows     builder        → Workflows context (lazy)
        └── harness       builder        → Agents.AgentConfig → HarnessBuilder.build_harness
```

`build()` returns an `AgentVerseInstance`: `harness`, `event_log`,
`agent_config`, `roster`, `patterns`, `pattern_names`, `swarm`, `workflow_context`.
Use `.without_harness()` to resolve config/roster/patterns/swarm-plan only.

## Config reference

| section | fields | what it controls |
|---|---|---|
| `llm` | provider, model, base_url, api_key_env, temperature, max_tokens, fallback_model, reasoning_effort | model resolution via `Utils.ModelFactory.resolve_model` |
| `tools` | preset (full/minimal/coding/partner_safe/default), include, exclude, mcp_servers[], policy | tool surface + MCP attachments |
| `memory` | enabled, backend (engine/agent_memory/cognee/none), path, session_id | memory subsystem |
| `context` | budget, manager (agentic/default/off), compact_to, keep_recent_turns, max_steps | context engineering |
| `workers` | enabled, max_concurrency, timeout, max_depth, agent_max_steps, wait_* | `BackgroundWorkers` engine |
| `subagents` | `list[SubAgentSpec]` — id, role, prompt, model, tools, max_steps, memory, preset | delegable roster (`MultiAgents.Delegate`, `Swarm`, `AgentBuilder`) |
| `swarm` | enabled, name, yaml_path, yaml_text, project, agents(count), budget_tokens, shared, private, model, effort, max_agents, max_total_tokens | neural-swarms harness launch |
| `patterns` | mode (all/none/selected), names[], options{} | design-pattern selection |
| `hitl` | enabled, auto_approve, deny_above, approver callable | human-in-the-loop permissions |
| `orchestration` | preset, multi_agent, allow_delegate, profile, sandbox, sandbox_image, a2a_endpoints, checkpoint_on_start | harness behaviour |
| `workflows` | ids[], auto_match | bind `Workflows/Flows/*` to the agent |
| `observability` | tracing, log_path, event_stream | event log / tracing |
| `extra` | dict | escape hatch passed through |

## Examples

```python
# minimal
agent = AgentVerseBuilder().goal("Summarize invoices").workspace(".").build()

# full
agent = (
    AgentVerseBuilder()
    .named("finance-copilot")
    .goal("Answer finance questions with citations")
    .workspace("./finance-app")
    .with_model("gpt-4o", temperature=0.2)
    .with_tools(preset="partner_safe",
                mcp_servers=[{"name": "docs", "command": ["npx", "-y", "docs-mcp"]}])
    .with_memory(backend="agent_memory")
    .with_context(budget=128000, manager="agentic")
    .with_workers(max_concurrency=8, max_depth=2)
    .with_subagents([
        {"id": "researcher", "role": "research", "prompt": "find sources"},
        {"id": "writer", "role": "write", "prompt": "draft the answer"},
    ])
    .with_patterns(names=["react", "orchestrator_workers", "tiered_memory"])
    .with_hitl(auto_approve="workspace_write", approver=my_approver)
    .with_workflows(ids=["order-support"])
    .with_observability(tracing=True)
    .build()
)

# config-driven (e.g. from API)
agent = AgentVerseBuilder(AgentVerseConfig.from_dict(payload)).build()
```

## Design patterns

`Agents/Builder/patterns.py` catalogs every pattern under
`Agents/Agents/DesignPatterns/`:

- **cognitive** — planner_executor, query_decomposition, react, reflection, reflex, tree_search
- **collaborative** — chaining, debate, orchestrator_workers, parallelization, routing
- **operational** — durable_execution, event_triggers, guardrails, human_checkpoint, improvement_loop, model_routing, verification_loop
- **structural** — augmented_llm, code_action, context_engineering, tiered_memory, tool_selection
- **extended** — context, memory, modes

`with_patterns(mode="all")` enables the whole catalog; `"selected"` + `names`
picks specific ones; modules are imported lazily at build time.

## Swarm generation

`SwarmSpec` has two modes:

- **explicit** — `yaml_path`/`yaml_text`: validated by `SwarmHarness.validate`
  then launched via `SwarmHarness.launch` (supervisor + events.db + webview).
- **generated** — set `agents=N` (or pass `subagents`): the builder
  synthesises a swarm YAML (one agent per subagent, budget split evenly)
  and launches it. `private`, `shared`, `effort`, `model` map through.

Caps (`max_agents`, `max_total_tokens`) are enforced by the validator.

## REST API

`API/routes.py` exposes the same surface:

- `POST /v1/builder/agents` — build from a config dict (`run_harness=false` to resolve only)
- `GET  /v1/builder/agents` — list built agents
- `GET  /v1/builder/patterns` — the pattern catalog
- `POST /v1/swarms/launch` — launch a swarm YAML
- `GET  /v1/swarms`, `GET /v1/swarms/{id}`, `POST /v1/swarms/{id}/stop`
