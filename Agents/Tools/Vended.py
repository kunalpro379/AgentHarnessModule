from __future__ import annotations

from typing import Any, Callable


def register_vended_tools(registry: Any, agent: Any, *,
                          event_emitter: Callable | None = None,
                          max_steps: int | None = None,
                          multi_agent: bool = True) -> None:
    """Register all agent-pattern tools (delegate/subagent, deep agents,
    swarm, graph, agent network, agent-to-agent-com client) onto a ToolRegistry.

    This is the canonical Tools/-level surface for the strands vended
    multi-agent tools; implementations live in Application.MultiAgents.
    """
    from Agents.MultiAgents.Delegate import register_delegate_tools
    from Agents.MultiAgents.DeepAgents import register_deep_agent_tools

    register_delegate_tools(registry, agent, max_steps=max_steps)
    register_deep_agent_tools(registry, agent, event_emitter=event_emitter)
    if getattr(agent.config, "allow_builder", True):
        from Agents.Tools.BuilderTools import register_builder_tools
        register_builder_tools(registry, agent,
                               event_emitter=event_emitter)
    try:
        from Agents.Tools.WorkflowTools import register_workflow_tools
        register_workflow_tools(registry, agent,
                                event_emitter=event_emitter)
    except Exception:
        pass
    if multi_agent:
        from Agents.MultiAgents.OrchestratorTools import (
            register_orchestrator_tools)
        register_orchestrator_tools(registry, agent)


def register_hitl_tools(registry: Any,
                        hitl_approver: Callable[[str, dict, Any], Any]
                        ) -> None:
    """Register ask_human and handoff_to_user routed through an approver."""
    from Agents.HITL.AskHuman import (register_ask_human_tool,
                                           register_handoff_tool)
    from Agents.HITL.Permission import Risk

    register_ask_human_tool(
        registry, lambda req: str(hitl_approver("__ask_human__", req, Risk.READ)))
    register_handoff_tool(
        registry,
        lambda req: str(hitl_approver("__handoff_to_user__", req, Risk.READ)))


VENDED_TOOL_NAMES = [
    "delegate", "run_deep_agents", "update_checklist", "run_swarm",
    "run_agent_graph", "agent_directory", "message_agent", "agent_to_agent_com_client",
    "ask_human", "handoff_to_user",
    "build_agent", "run_agent", "list_agents",
    "build_automation", "run_automation", "list_automations",
    "schedule_automation",
    "list_workflow_node_types", "execute_workflow_node",
    "build_workflow", "run_workflow",
]
