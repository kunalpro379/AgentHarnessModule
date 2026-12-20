"""Swarm harness — launch a swarm of coding agents, follow it live.

Ported from neural-swarms into AgentVerse's Agents/MultiAgents tree.

Modules (single responsibility each):
    config.py       swarm YAML schema (agents, policies, templates, environment)
    home.py         where runs/providers/requests live (~/.agentverse-swarms)
    permissions.py  ACP permission decisions from grants
    sandbox.py      OS sandbox (seatbelt) profiles + adapter env/session helpers
    providers.py    which agent CLIs are configured + their keys
    validate.py     swarm file checks before launch
    store.py        events.db — the only writer
    launch.py       validate → freeze prompts → drop a launch request
    supervisor.py   background supervisor: requests → harness processes + web view
    agents.py       Agent / ClaudeAgent / CodexAgent runtimes + usage accounting
    world.py        the swarm's MCP environment relay host
    postoffice.py   mail delivery, wake-ups, budgets, spawning
    runner.py       run_swarm — the per-run harness entry point
    views.py        read-only views: watch / ls / wait / summary
    cli.py          the `agentverse-swarm` command
    mailbox.py      agent-side MCP server (send_message / spawn_agent / approve)
    envlink.py      agent-side relay to the swarm environment
    webview.py      HTTP + SSE run viewer (assets in web/)
"""
from Agents.MultiAgents.SwarmHarness.launch import launch
from Agents.MultiAgents.SwarmHarness.runner import run_swarm

__all__ = ["launch", "run_swarm"]
