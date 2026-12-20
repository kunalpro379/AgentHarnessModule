"""Edge — directed connection between nodes with optional condition.

Edges form the workflow DAG. `when` is evaluated against WorkflowState;
if omitted the edge is unconditional.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from Agents.Core.state import WorkflowState


@dataclass
class Edge:
    source: str
    target: str
    when: Callable[[WorkflowState], bool] | None = None
    label: str | None = None            # for diagram rendering

    def matches(self, state: WorkflowState) -> bool:
        return self.when is None or bool(self.when(state))
