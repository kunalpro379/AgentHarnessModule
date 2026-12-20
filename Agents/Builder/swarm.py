"""SwarmSpec -> a swarm the agent can run.

Two modes:
  * in-process (default) — the builder's subagents become nodes of
    `Agents.MultiAgents.Swarm`, each running on our own Harness. Nothing
    external is started; the coordinator gets a `run_team_swarm` tool.
  * external — only when `yaml_path`/`yaml_text` is given explicitly. The
    file is validated and launched through `Agents.MultiAgents.SwarmHarness`
    (which runs whatever agent programs that file names).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from Agents.Tools.BaseTool import ToolOutput

from .config import SubAgentSpec, SwarmSpec

TEAM_SWARM_TOOL = "run_team_swarm"


def _team_agents(spec: SwarmSpec, subagents: list[SubAgentSpec]) -> list[dict[str, Any]]:
    """Swarm node specs for `Agents.MultiAgents.Swarm` from the builder config."""
    agents = subagents or [
        SubAgentSpec(id=f"worker-{i + 1}", role=f"worker {i + 1}",
                     prompt="Complete your assigned part of the goal.")
        for i in range(spec.agents or 2)
    ]
    nodes = []
    for a in agents[: max(1, spec.max_agents)]:
        role = " — ".join(p for p in (a.role, a.prompt) if p) or a.id
        nodes.append({
            "name": a.id,
            "role": role,
            "max_steps": a.max_steps or 15,
            "preset": a.preset or "minimal",
        })
    return nodes


def launch(spec: SwarmSpec, subagents: list[SubAgentSpec], workspace: Path) -> dict[str, Any]:
    """Prepare the swarm. In-process unless an explicit swarm file was given."""
    if not (spec.yaml_path or spec.yaml_text):
        return {"mode": "in_process", "name": spec.name,
                "tool": TEAM_SWARM_TOOL, "agents": _team_agents(spec, subagents)}

    from Agents.MultiAgents.SwarmHarness.config import Caps, load
    from Agents.MultiAgents.SwarmHarness.launch import launch as swarm_launch
    from Agents.MultiAgents.SwarmHarness.validate import validate

    if spec.yaml_path:
        path = Path(spec.yaml_path)
        text, base, label = path.read_text(encoding="utf-8"), path.parent, str(path)
    else:
        text, base, label = spec.yaml_text, workspace, "<inline>"

    config = load(label, text)
    caps = Caps(max_agents=spec.max_agents, max_total_tokens=spec.max_total_tokens)
    problems = validate(config, caps, base=base)
    if problems:
        raise ValueError("swarm config invalid:\n" + "\n".join(problems))
    run_id = swarm_launch(label, caps=caps, text=text, project=spec.project or str(workspace))
    return {"mode": "external", "run_id": run_id, "swarm_file": label}


def register_team_swarm_tool(harness: Any, swarm: dict[str, Any]) -> None:
    """Give the coordinator a tool that runs the configured team in-process."""
    from Agents.HITL.Permission import Risk
    from Agents.MultiAgents.Swarm import Swarm

    agents = list(swarm.get("agents") or [])
    if not agents:
        return
    names = ", ".join(a["name"] for a in agents)

    def run_team_swarm(task: str, entry_point: str = "") -> ToolOutput:
        """Run the configured agent team on a task. Agents hand work to each other and share context.

        Args:
            task: The full task for the team, with everything they need to know.
            entry_point: Name of the agent that starts (default: the first one).
        """
        if not str(task or "").strip():
            return ToolOutput("task must not be empty", is_error=True)
        try:
            result = Swarm(harness, [dict(a) for a in agents], entry_point=entry_point,
                           id=str(swarm.get("name") or "team")).run(task)
        except Exception as error:
            return ToolOutput(f"Team swarm failed: {error}", is_error=True)
        return ToolOutput(result.to_output())

    run_team_swarm.__doc__ = (run_team_swarm.__doc__ or "") + f"\n\nTeam members: {names}."
    harness.tools.register(run_team_swarm, name=TEAM_SWARM_TOOL, risk=Risk.WORKSPACE_WRITE)
