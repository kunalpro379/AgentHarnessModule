"""WorkflowBuilder â€” fluent API for graph construction.

    wf = (WorkflowBuilder("order-flow")
        .agent("triage", agent=triage)
        .tool("fetch", "lookup_order", args_from={"id": "order_id"})
        .human("approve", prompt="Approve refund?")
        .edge("triage", "fetch", when=lambda s: s.vars["intent"] == "status")
        .edge("fetch", "approve").edge("approve", "__end__")
        .build())
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from Workflows.Core.edge import Edge

if TYPE_CHECKING:
    from Agents.Core.state import WorkflowState
from Workflows.Core.graph import WorkflowGraph
from Workflows.Core.node import NodeKind, WorkflowNode

END = "__end__"


class WorkflowBuilder:
    def __init__(self, workflow_id: str, name: str | None = None) -> None:
        self._graph = WorkflowGraph(workflow_id, name)
        self._pending_edges: list[tuple[str, str, Callable | None]] = []

    # ---- node factories ----------------------------------------------------
    def agent(self, node_id: str, *, agent: Any, **cfg: Any) -> "WorkflowBuilder":
        """agent = BaseAgent | AgentSpec | registry key string."""
        return self._node(node_id, NodeKind.AGENT, {"agent": agent, **cfg})

    def tool(self, node_id: str, tool_key: str, *, args_from: dict | None = None,
             **cfg: Any) -> "WorkflowBuilder":
        return self._node(node_id, NodeKind.TOOL,
                          {"tool": tool_key, "args_from_state": args_from or {}, **cfg})

    def transform(self, node_id: str, fn: Callable[[WorkflowState], dict]) -> "WorkflowBuilder":
        return self._node(node_id, NodeKind.TRANSFORM, {"fn": fn})

    def subworkflow(self, node_id: str, graph: WorkflowGraph) -> "WorkflowBuilder":
        return self._node(node_id, NodeKind.SUBWORKFLOW, {"graph": graph})

    def parallel(self, node_id: str, branches: list[str]) -> "WorkflowBuilder":
        return self._node(node_id, NodeKind.PARALLEL, {"branches": branches})

    def human(self, node_id: str, *, prompt: str,
              input_schema: dict | None = None) -> "WorkflowBuilder":
        return self._node(node_id, NodeKind.HUMAN,
                          {"prompt": prompt, "input_schema": input_schema or {}})

    def condition(self, node_id: str, *, when: Callable[[WorkflowState], bool],
                  then: str, otherwise: str) -> "WorkflowBuilder":
        return self._node(node_id, NodeKind.CONDITION,
                          {"when": when, "then": then, "else": otherwise})

    # ---- edges ---------------------------------------------------------------
    def edge(self, source: str, target: str,
             when: Callable[[WorkflowState], bool] | None = None) -> "WorkflowBuilder":
        self._pending_edges.append((source, target, when))
        return self

    def _node(self, node_id: str, kind: NodeKind, config: dict) -> "WorkflowBuilder":
        self._graph.add_node(WorkflowNode(id=node_id, kind=kind, config=config))
        return self

    # ---- terminal --------------------------------------------------------------
    def build(self) -> WorkflowGraph:
        """Materialize pending edges and return the validated WorkflowGraph."""
        for source, target, when in self._pending_edges:
            self._graph.add_edge(Edge(source=source, target=target, when=when))
        self._pending_edges.clear()
        return self._graph
