"""Workflow/agent state, state machine, and checkpointing (Memento).

A Checkpoint is a serializable snapshot of WorkflowState + per-agent
AgentState, chained via parent ids for replay.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Protocol

from pydantic import BaseModel, Field


class NodeStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    WAITING_HUMAN = "waiting_human"
    SKIPPED = "skipped"


class WorkflowState(BaseModel):
    """Mutable state carried through a workflow run."""

    run_id: str
    workflow_id: str
    node_id: str | None = None
    variables: dict[str, Any] = Field(default_factory=dict)
    cursor: int = 0
    checkpoint_seq: int = 0
    status: NodeStatus = NodeStatus.PENDING


class AgentState(BaseModel):
    """Per-agent scratchpad inside a run (pattern-specific payload)."""

    messages: list[dict[str, Any]] = Field(default_factory=list)
    iteration: int = 0
    scratchpad: dict[str, Any] = Field(default_factory=dict)


class Checkpoint(BaseModel):
    """Memento: full serializable snapshot at a point in time."""

    checkpoint_id: str
    run_id: str
    workflow_state: WorkflowState
    agent_states: dict[str, AgentState] = Field(default_factory=dict)
    parent_id: str | None = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    reason: str = "auto"        # auto | human_gate | error | manual


class StateMachine:
    """Guards legal NodeStatus transitions; emits StateTransition events."""

    _ALLOWED: dict[NodeStatus, set[NodeStatus]] = {
        NodeStatus.PENDING: {NodeStatus.RUNNING, NodeStatus.SKIPPED},
        NodeStatus.RUNNING: {
            NodeStatus.SUCCEEDED, NodeStatus.FAILED,
            NodeStatus.WAITING_HUMAN,
        },
        NodeStatus.FAILED: {NodeStatus.RUNNING, NodeStatus.SKIPPED},
        NodeStatus.WAITING_HUMAN: {
            NodeStatus.RUNNING, NodeStatus.SUCCEEDED, NodeStatus.FAILED,
        },
        NodeStatus.SUCCEEDED: set(),
        NodeStatus.SKIPPED: set(),
    }

    @classmethod
    def can_transition(cls, frm: NodeStatus, to: NodeStatus) -> bool:
        return to in cls._ALLOWED.get(frm, set())

    @classmethod
    def transition(cls, state: WorkflowState, to: NodeStatus) -> WorkflowState:
        """Validate + apply transition. Raises IllegalTransition on violation."""
        ...


class IllegalTransition(Exception):
    pass


class CheckpointStore(Protocol):
    """Persistence port for checkpoints (sqlite/pg/object-store adapters)."""

    async def save(self, ckpt: Checkpoint) -> str: ...
    async def load(self, checkpoint_id: str) -> Checkpoint: ...
    async def latest(self, run_id: str) -> Checkpoint | None: ...
    async def list_for_run(self, run_id: str) -> list[Checkpoint]: ...
