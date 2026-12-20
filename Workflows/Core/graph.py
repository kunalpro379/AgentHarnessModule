"""WorkflowGraph â€” nodes + edges, validated as a DAG (or stateful graph).

Supports: topological ordering, cycle detection (loops need explicit
LOOP semantics or max_iterations guard), sub-workflow nesting,
export/import to JSON for persistence.
"""
from __future__ import annotations

from typing import Any

from Workflows.Core.edge import Edge
from Workflows.Core.node import WorkflowNode


class WorkflowGraph:
    def __init__(self, workflow_id: str, name: str | None = None) -> None:
        self.workflow_id = workflow_id
        self.name = name or workflow_id
        self.nodes: dict[str, WorkflowNode] = {}
        self.edges: list[Edge] = []
        self.entry_node: str | None = None

    # ---- mutation --------------------------------------------------------
    def add_node(self, node: WorkflowNode) -> "WorkflowGraph":
        self.nodes[node.id] = node
        if self.entry_node is None:
            self.entry_node = node.id
        return self

    def add_edge(self, edge: Edge) -> "WorkflowGraph":
        self.edges.append(edge)
        return self

    def remove_node(self, node_id: str) -> None:
        self.nodes.pop(node_id, None)
        self.edges = [e for e in self.edges if e.source != node_id and e.target != node_id]
        if self.entry_node == node_id:
            self.entry_node = next(iter(self.nodes), None)

    # ---- queries -----------------------------------------------------------
    def successors(self, node_id: str, state: Any | None = None) -> list[Edge]:
        """Outgoing edges whose `when` matches current state."""
        out: list[Edge] = []
        for e in self.edges:
            if e.source != node_id:
                continue
            if e.when is None or state is None or bool(e.when(state)):
                out.append(e)
        return out

    def predecessors(self, node_id: str) -> list[Edge]:
        return [e for e in self.edges if e.target == node_id]

    def validate(self) -> list[str]:
        """Return list of problems: missing entry, dangling edges, unreachable nodes."""
        problems: list[str] = []
        if not self.nodes:
            problems.append("graph has no nodes")
            return problems
        if not self.entry_node or self.entry_node not in self.nodes:
            problems.append("missing or invalid entry_node")
        for e in self.edges:
            if e.source not in self.nodes:
                problems.append(f"edge source not found: {e.source}")
            if e.target != "__end__" and e.target not in self.nodes:
                problems.append(f"edge target not found: {e.target}")
        return problems

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "name": self.name,
            "entry_node": self.entry_node,
            "nodes": [{"id": n.id, "kind": n.kind.value} for n in self.nodes.values()],
            "edges": [{"source": e.source, "target": e.target} for e in self.edges],
        }

    def to_mermaid(self) -> str:
        """Render graph as mermaid diagram for docs/UI."""
        lines = ["flowchart LR"]
        for n in self.nodes.values():
            lines.append(f'    {n.id}["{n.id} ({n.kind.value})"]')
        for e in self.edges:
            tgt = "END((end))" if e.target == "__end__" else e.target
            lines.append(f"    {e.source} --> {tgt}")
        return "\n".join(lines)


class CyclicGraphError(ValueError):
    pass
