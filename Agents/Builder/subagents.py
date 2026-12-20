"""SubAgentSpec list -> harness agent_roster entries.

Roster entries are plain dicts consumed by `MultiAgents.Delegate`,
`MultiAgents.Swarm` and `Agents.AgentBuilder`:

    {id: {role, description, skills, spec: {preset, max_steps, allow_edit, model}}}
"""
from __future__ import annotations

from .config import SubAgentSpec


def to_roster(specs: list[SubAgentSpec]) -> dict[str, dict]:
    """Convert builder subagent specs into a roster dict for AgentConfig."""
    roster: dict[str, dict] = {}
    for spec in specs:
        entry = {
            "role": spec.role or spec.id,
            "description": spec.prompt or spec.role or spec.id,
            "skills": list(spec.tools),
            "spec": {
                "preset": spec.preset or "minimal",
                "max_steps": spec.max_steps,
                "allow_edit": False,
                "model": spec.model,
                "memory": spec.memory,
            },
        }
        # `tools` doubles as the skills list for delegate/swarm resolution.
        if spec.prompt:
            entry["prompt"] = spec.prompt
        roster[spec.id] = entry
    return roster


def count(specs: list[SubAgentSpec]) -> int:
    return len(specs)
