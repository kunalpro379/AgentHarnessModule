"""WorkflowNode — one unit of work in a graph.

Kinds:
  AGENT    — runs an AgentSpec through a pattern (the common case)
  TOOL     — direct tool call
  TRANSFORM— pure python function on state variables
  SUBWORKFLOW — nested WorkflowGraph (Composite pattern)
  PARALLEL — fan-out group of nodes
  HUMAN    — pause for approval/input (Human-in-the-loop)
  CONDITION— routing node evaluated on state
  END      — terminal
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class NodeKind(str, Enum):
    AGENT = "agent"
    TOOL = "tool"
    TRANSFORM = "transform"
    SUBWORKFLOW = "subworkflow"
    PARALLEL = "parallel"
    HUMAN = "human"
    CONDITION = "condition"
    END = "end"


@dataclass
class NodeResult:
    ok: bool
    output: Any = None
    error: str | None = None
    next_node: str | None = None       # explicit override of edge routing
    checkpoint_id: str | None = None


@dataclass
class WorkflowNode:
    id: str
    kind: NodeKind
    config: dict[str, Any] = field(default_factory=dict)
    # kind-specific payloads:
    #   AGENT       → {"agent": AgentSpec | agent_name}
    #   TOOL        → {"tool": str, "args_from_state": {...}}
    #   TRANSFORM   → {"fn": Callable[[WorkflowState], dict]}
    #   SUBWORKFLOW → {"graph": WorkflowGraph}
    #   PARALLEL    → {"branches": [node_ids]}
    #   HUMAN       → {"prompt": str, "input_schema": dict}
    #   CONDITION   → {"when": Callable[[WorkflowState], bool], "then": id, "else": id}

    timeout_s: float | None = None
    retries: int = 0
    on_error: str = "fail"              # fail | skip | goto:<node>
