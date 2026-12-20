# Swarm — multi-agent harness

Ported from `neural-swarms` (`DONTREADME/neural-swarms`) into AgentVerse's
`Agents/MultiAgents` tree, split by single responsibility.

A swarm is **one YAML file**: who the agents are, what each is told, who may
message whom, what they may write, and token budgets. The harness runs them,
delivers `send_message` mail, enforces policies/budgets in code (not just in
prompts), and records every event to SQLite.

## Layout

| module | responsibility |
|---|---|
| `config.py` | swarm YAML schema (`SwarmConfig`, policies, templates, `Caps`) |
| `home.py` | paths — `~/.agentverse-swarms/` (override: `$AGENTVERSE_SWARM_HOME`) |
| `permissions.py` | ACP `session/request_permission` decisions from grants |
| `sandbox.py` | macOS seatbelt profiles, adapter env/session helpers |
| `providers.py` | configured agent CLIs + their keys (`providers.json`) |
| `validate.py` | pre-launch checks (ids, budgets, reachability, spawn rights) |
| `store.py` | `events.db` — the only writer |
| `launch.py` | validate → freeze prompts → drop a request in `requests/` |
| `supervisor.py` | background supervisor: requests → harness processes + heartbeat |
| `agents.py` | `Agent` (ACP), `ClaudeAgent`, `CodexAgent` runtimes + usage |
| `world.py` | the swarm's MCP environment (one server per run) |
| `postoffice.py` | mail delivery, wake-ups, budgets, `spawn_agent` |
| `runner.py` | `run_swarm` — per-run harness entry |
| `views.py` | read-only views: `watch`, `ls`, `wait`, `summary`, `show` |
| `cli.py` | the `agentverse-swarm` command |
| `mailbox.py` | agent-side MCP server: `send_message`, `spawn_agent`, `approve` |
| `envlink.py` | agent-side relay to the swarm environment |
| `webview.py` + `web/` | HTTP + SSE run viewer at `http://localhost:8642` |
| `skill/` | `neural-swarm-god` skill installed by `init` |
| `environments/` | example worlds (market, gpt2-adder, `mcp.py` template) |

## Usage

```bash
python -m Agents.MultiAgents.Swarm init          # install the swarm skill
python -m Agents.MultiAgents.Swarm providers     # set up agent CLIs / API keys
python -m Agents.MultiAgents.Swarm validate swarm.yaml
python -m Agents.MultiAgents.Swarm launch swarm.yaml --project .
python -m Agents.MultiAgents.Swarm wait <id>
python -m Agents.MultiAgents.Swarm watch <id>
python -m Agents.MultiAgents.Swarm ls | stop <id> | up | down
```

Python API:

```python
from Agents.MultiAgents.Swarm import launch
run_id = launch("swarm.yaml", project=".")
```

## Notes

- Agent adapters (`claude`, `codex`, `*-acp`) are sandboxed with macOS
  `sandbox-exec` — full runs need macOS, like upstream. The supervisor,
  mailbox, permissions and views are platform-neutral.
- `mailbox.py`/`envlink.py` run as standalone scripts inside each agent's
  sandbox; they locate the package via the repo root on `sys.path`.
- State lives in `~/.agentverse-swarms/` (`$AGENTVERSE_SWARM_HOME`), never in
  the project. `$AGENTVERSE_SWARM_COMMANDS` widens the allowed agent programs.
- Upstream tests (`DONTREADME/neural-swarms/tests`) were not ported; they
  target the original `neural_swarms` package layout.
