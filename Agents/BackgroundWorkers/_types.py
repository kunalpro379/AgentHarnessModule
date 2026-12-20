"""Internal types for background task execution."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

TaskKind = Literal["tool", "subagent"]
TaskStatus = Literal["queued", "working", "completed", "failed", "cancelled"]

TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})


def is_terminal(status: str) -> bool:
    """Return whether a task status is terminal."""
    return status in TERMINAL_STATUSES


class CancelSignal(threading.Event):
    """Thread-compatible cancellation signal with an abort reason."""

    def __init__(self) -> None:
        """Initialize an unset signal."""
        super().__init__()
        self.reason: object | None = None
        self._lock = threading.Lock()

    @property
    def aborted(self) -> bool:
        """Return whether cancellation was requested."""
        return self.is_set()

    def abort(self, reason: object | None = None) -> None:
        """Request cancellation once."""
        with self._lock:
            if self.is_set():
                return
            self.reason = reason
            self.set()


@dataclass
class TaskOutcome:
    """Result of one background execution."""

    status: Literal["completed", "failed"] = "completed"
    result: str = ""
    error: dict[str, str] | None = None


@dataclass
class BackgroundTaskRecord:
    """State tracked for one background task."""

    task_id: str
    kind: TaskKind
    name: str
    status: TaskStatus = "queued"
    payload: dict[str, Any] = field(default_factory=dict)
    result: str | None = None
    error: dict[str, str] | None = None
    created_at: str = ""
    last_updated_at: str = ""
    step: int = 0
    delivered: bool = False
    cancel_signal: CancelSignal = field(default_factory=CancelSignal)
    execute: Callable[["BackgroundTaskRecord"], TaskOutcome] | None = field(
        default=None, repr=False, compare=False
    )
