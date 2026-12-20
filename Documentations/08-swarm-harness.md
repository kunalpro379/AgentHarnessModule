# 08 — Swarm Harness (`Agents/MultiAgents/SwarmHarness`)

Ported from `neural-swarms`. A swarm is **one YAML file** describing a team
of coding agents; the harness runs them, delivers messages, enforces rules
in code, and records everything.

## Concepts

| concept | where | what |
|---|---|---|
| swarm file | `config.py` | `SwarmConfig`: agents, policies, templates, swarm settings, environment |
| launch | `launch.py` | validate → freeze prompts → drop request in `requests/` |
| supervisor | `supervisor.py` | one background process: claims requests, spawns harnesses, heartbeat, web view |
| harness/run | `runner.py` + `postoffice.py` | per-run asyncio loop: mail delivery, wake-ups, budgets, spawning |
| agents | `agents.py` | `Agent` (ACP stdio), `ClaudeAgent`, `CodexAgent` runtimes |
| mailbox | `mailbox.py` | agent-side MCP server: `send_message`, `spawn_agent`, `approve` |
| environment | `world.py` + `envlink.py` | one MCP "world" per run (market/game), relayed per-agent |
| permissions | `permissions.py` + `sandbox.py` | grant-based ACP decisions + macOS seatbelt sandbox |
| providers | `providers.py` | which agent CLIs/keys are configured (`providers.json`) |
| store/views | `store.py`, `views.py`, `webview.py` | `events.db` (only writer) + watch/ls/wait/summary + HTTP+SSE viewer |

## Message flow

1. Agent calls `send_message` (mailbox MCP) → file lands in its `.outbox/`.
2. `PostOffice.collect` picks it up → policy check (`send`/`write`/`spawn` grants) → `messages` table → recipient inbox.
3. Idle/dormant recipient gets woken with a prompt; busy ones get it at turn end.
4. `expect_reply` creates a tracked request settled by reply/receipt/failure.
5. Run ends when nobody is busy and no wakeable mail remains ("quiescent").

## Policies (enforced, not suggested)

- `send` — who may start conversations; replies are always allowed once.
- `write`/`read` — shared-folder grants (+ `project` for the user's real folder).
- `spawn` — templates an agent may instantiate, with `max`/`depth` limits;
  children never exceed the parent's rights or budget.
- `network` — best-effort tool policy (ACP-level; adapters still need net for models).
- `private: true` — agents can't read each other's folders.

## Budgets

Per-agent `budget_tokens`, optional swarm-wide `budget_tokens` (shared pool).
At 80% a warning is injected; at 100% the agent (or everyone) is cut off.

## Usage

```bash
python -m Agents.MultiAgents.SwarmHarness providers     # set up agent CLIs
python -m Agents.MultiAgents.SwarmHarness validate swarm.yaml
python -m Agents.MultiAgents.SwarmHarness launch swarm.yaml --project .
python -m Agents.MultiAgents.SwarmHarness wait <id> | watch <id> | ls | stop <id>
python -m Agents.MultiAgents.SwarmHarness up            # supervisor + web :8642
python -m Agents.MultiAgents.SwarmHarness down
```

Python: `from Agents.MultiAgents.SwarmHarness import launch; launch("swarm.yaml")`

Or via the builder: `AgentVerseBuilder().with_swarm(yaml_path=...)` /
`with_swarm(agents=3, budget_tokens=...)` (auto-generates the YAML).

## Platform note

Agent adapters (`claude`, `codex`, `*-acp`) are sandboxed with macOS
`sandbox-exec` — full runs need macOS (like upstream). Supervisor,
mailbox, permissions, providers, views and the builder integration are
platform-neutral; on other OSes `validate`/`providers`/views still work.

State: `~/.agentverse-swarms/` (`$AGENTVERSE_SWARM_HOME`), never in the project.
