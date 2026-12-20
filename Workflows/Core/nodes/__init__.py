"""Convenience re-exports for node kinds users reference in configs."""
from Workflows.Core.node import NodeKind, NodeResult, WorkflowNode
from Workflows.Core.edge import Edge

END = "__end__"

__all__ = ["NodeKind", "NodeResult", "WorkflowNode", "Edge", "END"]
