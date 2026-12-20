from __future__ import annotations

from typing import TYPE_CHECKING, Any

from Agents.Agents.AgentConfig import AgentConfig

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness
    from Agents.Tools.Registry import ToolRegistry


def child_background_settings(parent: "Harness") -> dict[str, Any]:
    bg = getattr(parent, "background", None)
    engine = getattr(bg, "engine", None) if bg is not None else None
    depth = getattr(bg, "depth", 0) if bg is not None else 0
    max_depth = getattr(bg, "max_depth", 3) if bg is not None else 3
    agent_max_steps = getattr(bg, "agent_max_steps", 40) if bg is not None else 40
    owner = getattr(bg, "owner", None) if bg is not None else None
    return {
        "engine": engine,
        "depth": depth,
        "max_depth": max_depth,
        "agent_max_steps": agent_max_steps,
        "owner": owner,
    }


def build_child_harness(
    parent: "Harness",
    *,
    tools: "ToolRegistry",
    max_steps: int = 15,
    background_engine=None,
    background_depth: int = 0,
    background_max_depth: int = 3,
    background_agent_max_steps: int = 40,
    background_owner=None,
    extra_never: tuple = (),
    preset: str = "minimal",
    subagent_id: str = "",
    subagent_role: str = "",
) -> "Harness":
    from Agents.Agents.Harness import Harness

    bg_enabled = background_engine is not None and background_depth <= background_max_depth
    config = AgentConfig(
        max_steps=max_steps,
        sandbox=parent.config.sandbox,
        preset=preset,
        context_budget=parent.config.context_budget,
        allow_delegate=False,
        background_tasks=bg_enabled,
        background_depth=background_depth,
        background_max_depth=background_max_depth,
        background_agent_max_steps=background_agent_max_steps,
        background_never=tuple(parent.config.background_never or ()) + tuple(extra_never),
        is_subagent=True,
        subagent_id=subagent_id,
        subagent_role=subagent_role,
    )
    emitter = getattr(parent.config, "event_emitter", None)
    if emitter is not None:
        config.event_emitter = emitter
    child = Harness(
        model=parent.model,
        workspace=parent.workspace,
        config=config,
        tools=tools,
        sandbox=parent.sandbox,
        policy=parent.policy,
        log=parent.log,
        background_engine=background_engine if bg_enabled else None,
        background_owner=background_owner,
    )
    child.state.memory = parent.state.memory
    child.state.run_memory = parent.state.run_memory
    return child
