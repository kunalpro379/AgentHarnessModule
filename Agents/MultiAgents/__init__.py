"""Multi-agent subsystems.

SwarmHarness: a declarative YAML harness (neural-swarms port) that launches teams of coding agents
(ACP adapters or the `claude`/`codex` CLIs), delivers mailbox messages,
enforces policies/budgets in code, and records every event to SQLite.

    from Agents.MultiAgents.SwarmHarness import launch
    run_id = launch("swarm.yaml", project=".")

CLI: `python -m Agents.MultiAgents.SwarmHarness <command>` (init/providers/validate/
launch/wait/watch/ls/stop/up/down/run).
"""

from .AgentToAgentCom import (
    AgentToAgentComAgent,
    AgentToAgentComAgentCard,
    AgentToAgentComArtifact,
    AgentToAgentComCapabilities,
    AgentToAgentComClientError,
    AgentToAgentComConverter,
    AgentToAgentComMessage,
    AgentToAgentComPart,
    AgentToAgentComServer,
    AgentToAgentComSkill,
    AgentToAgentComTask,
    AgentToAgentComTaskState,
    AgentToAgentComTaskStatus,
    HarnessAgentToAgentComExecutor,
    InMemoryAgentToAgentComTaskStore,
    make_agent_to_agent_com_client,
    register_agent_to_agent_com_client_tool,
)
from .AgentNetwork import AgentCard, AgentNetwork, register_network_tools
from .AgentTool import AgentAsTool
from .Base import MultiAgentBase
from .DeepAgents import DeepAgentOrchestrator, SubAgentTask, register_deep_agent_tools
from .Delegate import DelegateAgent, delegate_tools, register_delegate_tools
from .Graph import Graph, GraphBuilder, GraphEdge, GraphNode, GraphResult, GraphState
from .OrchestratorTools import register_graph_tool, register_orchestrator_tools, register_swarm_tool
from .Snapshot import Snapshot, SnapshotException, load_snapshot, take_snapshot
from .Spec import AgentSpec, Choice, Fixed, Inherit, Open
from .Architectures import ARCHITECTURES, list_architectures, list_inprocess_runs, run_architecture
from .Swarm import SharedContext, Swarm, SwarmNode, SwarmResult, SwarmState
from ._types import MetricsStats, MultiAgentResult, NodeResult, Status, UsageStats

__all__ = [
    "AgentToAgentComAgent",
    "AgentToAgentComAgentCard",
    "AgentToAgentComArtifact",
    "AgentToAgentComCapabilities",
    "AgentToAgentComClientError",
    "AgentToAgentComConverter",
    "AgentToAgentComMessage",
    "AgentToAgentComPart",
    "AgentToAgentComServer",
    "AgentToAgentComSkill",
    "AgentToAgentComTask",
    "AgentToAgentComTaskState",
    "AgentToAgentComTaskStatus",
    "AgentAsTool",
    "AgentSpec",
    "Choice",
    "AgentCard",
    "AgentNetwork",
    "DeepAgentOrchestrator",
    "DelegateAgent",
    "Graph",
    "GraphBuilder",
    "GraphEdge",
    "GraphNode",
    "GraphResult",
    "GraphState",
    "HarnessAgentToAgentComExecutor",
    "Fixed",
    "Inherit",
    "InMemoryAgentToAgentComTaskStore",
    "MetricsStats",
    "MultiAgentBase",
    "MultiAgentResult",
    "NodeResult",
    "Open",
    "SharedContext",
    "Snapshot",
    "SnapshotException",
    "Status",
    "SubAgentTask",
    "ARCHITECTURES",
    "list_architectures",
    "list_inprocess_runs",
    "run_architecture",
    "Swarm",
    "SwarmNode",
    "SwarmResult",
    "SwarmState",
    "UsageStats",
    "delegate_tools",
    "load_snapshot",
    "make_agent_to_agent_com_client",
    "register_agent_to_agent_com_client_tool",
    "register_deep_agent_tools",
    "register_delegate_tools",
    "register_graph_tool",
    "register_network_tools",
    "register_orchestrator_tools",
    "register_swarm_tool",
    "take_snapshot",
]
