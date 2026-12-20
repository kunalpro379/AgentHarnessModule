

"""Asynchronous background task execution for the Harness agent.

Background workers spin up on demand and execute tasks off the agent loop:
either regular tool calls (same validate → permission → execute pipeline)
or delegated subagents. Results are delivered back to the model as
synthetic ``manage_background_task`` tool-call pairs.
"""

from __future__ import annotations

from ._engine import TaskEngine
from ._manager import (
    BACKGROUND_AGENT_TOOL_NAME,
    BACKGROUND_ARG,
    DEFAULT_MANAGE_TOOL_NAME,
    BackgroundTaskManager,
)
from ._types import (
    TERMINAL_STATUSES,
    BackgroundTaskRecord,
    CancelSignal,
    TaskOutcome,
    TaskStatus,
    is_terminal,
)

__all__ = [
    "BACKGROUND_AGENT_TOOL_NAME",
    "BACKGROUND_ARG",
    "DEFAULT_MANAGE_TOOL_NAME",
    "TERMINAL_STATUSES",
    "BackgroundTaskManager",
    "BackgroundTaskRecord",
    "CancelSignal",
    "TaskEngine",
    "TaskOutcome",
    "TaskStatus",
    "is_terminal",
]
