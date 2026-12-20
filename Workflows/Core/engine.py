"""WorkflowEngine â€” executes a WorkflowGraph against a WorkflowState.

Execution model:
  - single-threaded state machine by default (deterministic, checkpointable)
  - PARALLEL nodes fan out via asyncio.gather, fan-in barrier before next edge
  - every node transition â†’ StateMachine.transition + Checkpoint save
  - human gates â†’ status WAITING_HUMAN + HumanInputRequired event; resume()
    continues from checkpoint
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, AsyncIterator

from Workflows.Core.graph import WorkflowGraph
from Workflows.Core.node import NodeResult, WorkflowNode

if TYPE_CHECKING:
    from Agents.Core.container import Container
    from Agents.Core.events import AgentEvent
    from Agents.Core.state import CheckpointStore, WorkflowState


class WorkflowEngine:
    def __init__(
        self,
        container: "Container",
        checkpoints: "CheckpointStore | None" = None,
    ) -> None:
        self.container = container
        self.checkpoints = checkpoints
        self._runners: dict[str, Any] = {}   # node-kind â†’ NodeRunner

    def register_runner(self, kind: str, runner: Any) -> None:
        """Pluggable node executors (AgentNodeRunner, ToolNodeRunner, ...)."""
        ...

    async def run(
        self,
        graph: WorkflowGraph,
        input_data: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> WorkflowState:
        """Execute until END/terminal. Returns final state."""
        ...

    async def stream(
        self, graph: WorkflowGraph, input_data: dict[str, Any] | None = None
    ) -> AsyncIterator[AgentEvent]:
        """Run + yield every event (SSE-friendly)."""
        ...
        yield  # pragma: no cover

    async def resume(self, run_id: str, input_data: dict[str, Any] | None = None) -> WorkflowState:
        """Resume from latest checkpoint (post human-gate or crash)."""
        ...

    async def _run_node(self, node: WorkflowNode, state: WorkflowState) -> NodeResult:
        """Dispatch to kind-specific runner with timeout/retry wrapper."""
        ...

    async def _advance(self, state: WorkflowState, result: NodeResult) -> str | None:
        """Pick next node via edges/conditions/explicit override."""
        ...


class NodeRunner:
    """Base for kind-specific executors. Subclass per NodeKind."""

    kind: str

    async def run(self, node: WorkflowNode, state: WorkflowState) -> NodeResult:
        ...
