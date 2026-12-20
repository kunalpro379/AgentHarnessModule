from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, kw_only=True)
class AgentMetadata:
    session_id: str | None = None
    run_id: str | None = None
    agent_id: str | None = None


def metadata_for(agent: object) -> AgentMetadata:
    state = getattr(agent, "state", None)
    config = getattr(agent, "config", None)
    return AgentMetadata(
        session_id=getattr(state, "session_id", None)
        or getattr(config, "session_id", None),
        run_id=getattr(state, "run_id", None)
        or getattr(config, "run_id", None),
        agent_id=getattr(config, "subagent_id", "") or None)
