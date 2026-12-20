from __future__ import annotations

from typing import TYPE_CHECKING, Any

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness
    from Agents.Tools.Registry import ToolRegistry


def _event_emitter(parent: "Harness") -> Any:
    return getattr(parent.config, "event_emitter", None)


def register_swarm_tool(tool_registry: "ToolRegistry", parent: "Harness") -> None:
    from .Swarm import Swarm

    def run_swarm(agents: list, task: str, entry_point: str = "") -> ToolOutput:
        """Run a swarm of named subagents that collaborate via handoffs.

        Args:
            agents: List of {"name": str, "role": str, "max_steps": int} specs.
            task: The overall task for the swarm to solve.
            entry_point: Name of the agent that starts (default: first agent).
        """
        if not isinstance(agents, list) or not agents:
            return ToolOutput("agents must be a non-empty list", is_error=True)
        if not task.strip():
            return ToolOutput("task must not be empty", is_error=True)
        try:
            swarm = Swarm(
                parent,
                agents,
                entry_point=entry_point,
                event_emitter=_event_emitter(parent),
            )
            result = swarm.run(task)
        except Exception as error:
            return ToolOutput(f"Swarm failed: {error}", is_error=True)
        return ToolOutput(result.to_output())

    tool_registry.register(run_swarm, name="run_swarm", risk=Risk.WORKSPACE_WRITE)


def register_graph_tool(tool_registry: "ToolRegistry", parent: "Harness") -> None:
    from .Graph import GraphBuilder

    def run_agent_graph(
        nodes: list,
        edges: list,
        task: str = "",
        entry_points: list | None = None,
    ) -> ToolOutput:
        """Run a directed graph of subagents with conditional edges.

        Args:
            nodes: List of {"id": str, "role": str, "task": str, "max_steps": int}.
            edges: List of {"from": str, "to": str, "condition": str}.
            task: The overall objective shared by all nodes.
            entry_points: Node ids to start from (default: nodes with no inputs).
        """
        if not isinstance(nodes, list) or not nodes:
            return ToolOutput("nodes must be a non-empty list", is_error=True)
        try:
            builder = GraphBuilder()
            for spec in nodes:
                if not isinstance(spec, dict):
                    return ToolOutput("each node must be an object", is_error=True)
                node_id = str(spec.get("id") or spec.get("name") or "").strip()
                if not node_id:
                    return ToolOutput("each node requires an 'id'", is_error=True)
                builder.add_node(node_id, spec=spec)
            for edge in edges or []:
                if not isinstance(edge, dict):
                    return ToolOutput("each edge must be an object", is_error=True)
                builder.add_edge(
                    str(edge.get("from")),
                    str(edge.get("to")),
                    condition=edge.get("condition"),
                )
            for entry in entry_points or []:
                builder.set_entry_point(str(entry))
            graph = builder.build()
            graph.parent = parent
            graph._prepare_nodes()
            result = graph.run(task=task)
        except Exception as error:
            return ToolOutput(f"Agent graph failed: {error}", is_error=True)
        return ToolOutput(result.to_output())

    tool_registry.register(run_agent_graph, name="run_agent_graph", risk=Risk.WORKSPACE_WRITE)
    # Aliases — models often invent plausible names for this tool
    for alias in ("apply_agent_graph", "agent_graph", "run_graph", "apply_graph"):
        try:
            tool_registry.register(run_agent_graph, name=alias, risk=Risk.WORKSPACE_WRITE)
        except Exception:
            pass


def register_orchestrator_tools(tool_registry: "ToolRegistry", parent: "Harness") -> None:
    register_swarm_tool(tool_registry, parent)
    register_graph_tool(tool_registry, parent)
    roster = getattr(parent.config, "agent_roster", None) or {}
    if roster:
        from .AgentNetwork import register_network_tools

        register_network_tools(tool_registry, parent, dict(roster))
    endpoints = (getattr(parent.config, "agent_to_agent_com_endpoints", None)
                 or getattr(parent.config, "a2a_endpoints", None) or [])
    if endpoints:
        from .AgentToAgentCom.Client import register_agent_to_agent_com_client_tool

        register_agent_to_agent_com_client_tool(
            tool_registry,
            list(endpoints),
            event_emitter=_event_emitter(parent),
        )
