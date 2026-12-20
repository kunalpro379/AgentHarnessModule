"""Workflow engine core — graph model, execution engine, and universal adapters.

Framework internals; individual workflows live in `Workflows.Flows.<name>`.
"""
from Workflows.Core.adapters import (
    LangGraphAdapter,
    WorkflowAdapter,
    attach_flow_plugins,
    get_flow_adapter,
    register_custom_tool,
    register_node_as_tool,
    register_workflow_as_tool,
)
from Workflows.Core.builder import WorkflowBuilder
from Workflows.Core.edge import Edge
from Workflows.Core.engine import WorkflowEngine
from Workflows.Core.graph import WorkflowGraph
from Workflows.Core.node import NodeKind, NodeResult, WorkflowNode

__all__ = [
    "Edge",
    "LangGraphAdapter",
    "NodeKind",
    "NodeResult",
    "WorkflowAdapter",
    "WorkflowBuilder",
    "WorkflowEngine",
    "WorkflowGraph",
    "WorkflowNode",
    "attach_flow_plugins",
    "get_flow_adapter",
    "register_custom_tool",
    "register_node_as_tool",
    "register_workflow_as_tool",
]
