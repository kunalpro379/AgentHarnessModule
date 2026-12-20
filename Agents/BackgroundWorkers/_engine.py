"""Bounded in-process background task execution on daemon worker threads."""

from __future__ import annotations

import logging
import math
import queue
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from ._types import BackgroundTaskRecord, TaskOutcome, TaskKind, is_terminal

logger = logging.getLogger(__name__)

_DEFAULT_EXECUTION_FAILURE_MESSAGE = "Background task execution failed"


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class TaskEngine:
    """Run and track bounded background tasks.

    Mirrors the Strands ``InProcessTaskEngine``: a FIFO queue feeds a fixed
    pool of daemon worker threads. Each task gets a per-execution timeout
    (the thread cannot be killed, so a timeout marks the task failed and
    aborts its cancel signal cooperatively) and a ``CancelSignal``.
    """

    def __init__(
        self,
        *,
        max_concurrency: int = 4,
        timeout: float = math.inf,
        on_task_updated: Callable[[BackgroundTaskRecord], None] | None = None,
    ) -> None:
        """Initialize the engine.

        Args:
            max_concurrency: Maximum concurrent physical executions.
            timeout: Per-execution timeout in seconds, or infinity.
            on_task_updated: Best-effort update callback invoked after every
                committed state change. Called on worker threads.

        Raises:
            TypeError: If execution configuration is invalid.
        """
        if isinstance(max_concurrency, bool) or not isinstance(max_concurrency, int) or max_concurrency <= 0:
            raise TypeError(f"max_concurrency must be a positive finite integer, got {max_concurrency}")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or math.isnan(timeout) or timeout <= 0:
            raise TypeError(f"timeout must be a positive number or infinity, got {timeout}")
        self._max_concurrency = max_concurrency
        self._timeout = float(timeout)
        self._on_task_updated = on_task_updated
        self._tasks: dict[str, BackgroundTaskRecord] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._active: dict[str, threading.Timer | None] = {}
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._workers_started = 0
        self._shutdown = False

    # ------------------------------------------------------------------ API

    def submit(
        self,
        *,
        kind: TaskKind,
        name: str,
        execute: Callable[[BackgroundTaskRecord], TaskOutcome],
        payload: dict | None = None,
        step: int = 0,
    ) -> BackgroundTaskRecord:
        """Submit a task for execution."""
        now = _timestamp()
        record = BackgroundTaskRecord(
            task_id=str(uuid.uuid4()),
            kind=kind,
            name=name,
            status="queued",
            payload=payload or {},
            created_at=now,
            last_updated_at=now,
            step=step,
            execute=execute,
        )
        with self._lock:
            self._tasks[record.task_id] = record
        self._notify(record)
        self._ensure_workers()
        self._queue.put(record.task_id)
        return record

    def get(self, task_id: str) -> BackgroundTaskRecord | None:
        """Return a task record if it exists."""
        with self._lock:
            return self._tasks.get(task_id)

    def list(self) -> list[BackgroundTaskRecord]:
        """Return all task records."""
        with self._lock:
            return list(self._tasks.values())

    def remove(self, task_id: str) -> None:
        """Remove a terminal task."""
        with self._lock:
            record = self._tasks.get(task_id)
            if record is None:
                raise KeyError(f"Background task '{task_id}' was not found")
            if not is_terminal(record.status):
                raise RuntimeError(
                    f"Background task '{task_id}' cannot be removed before reaching a terminal status"
                )
            del self._tasks[task_id]

    def cancel(self, task_id: str, *, reason: str) -> BackgroundTaskRecord:
        """Cancel a non-terminal task.

        Queued tasks are marked cancelled and skipped by workers; working
        tasks are marked cancelled immediately and their cancel signal is
        aborted so cooperative tools can stop early.
        """
        with self._lock:
            record = self._tasks.get(task_id)
            if record is None:
                raise KeyError(f"Background task '{task_id}' was not found")
            if is_terminal(record.status):
                return record
            record.status = "cancelled"
            record.last_updated_at = _timestamp()
            if record.task_id in self._active:
                record.cancel_signal.abort(reason)
            snapshot = record
        self._notify(snapshot)
        with self._idle:
            self._idle.notify_all()
        return snapshot

    def cancel_all(self) -> None:
        """Cancel every non-terminal task. Safe from any thread."""
        for record in self.list():
            if is_terminal(record.status):
                continue
            try:
                self.cancel(record.task_id, reason="Cancellation requested")
            except Exception as error:
                logger.warning(
                    "task_id=<%s>, error=<%s> | background task cancellation failed",
                    record.task_id,
                    error,
                )

    def has_pending(self) -> bool:
        """Return whether any task is queued or physically executing."""
        with self._lock:
            return any(not is_terminal(r.status) for r in self._tasks.values())

    def wait_for_idle(self, timeout: float | None = None) -> bool:
        """Wait until no task is queued or physically executing.

        Returns:
            True if the engine went idle, False if ``timeout`` elapsed first.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._idle:
            while self._has_active_locked():
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self._idle.wait(remaining)
            return True

    def mark_delivered(self, task_id: str) -> None:
        """Mark a terminal task's result as delivered to the agent."""
        with self._lock:
            record = self._tasks.get(task_id)
            if record is not None:
                record.delivered = True

    def shutdown(self) -> None:
        """Stop accepting new work. Worker threads are daemons and exit with the process."""
        with self._lock:
            self._shutdown = True

    # ------------------------------------------------------------- workers

    def _has_active_locked(self) -> bool:
        return any(not is_terminal(r.status) for r in self._tasks.values())

    def _ensure_workers(self) -> None:
        with self._lock:
            while self._workers_started < self._max_concurrency and not self._shutdown:
                thread = threading.Thread(
                    target=self._worker_loop,
                    name=f"harness-bg-worker-{self._workers_started}",
                    daemon=True,
                )
                thread.start()
                self._workers_started += 1

    def _worker_loop(self) -> None:
        while True:
            task_id = self._queue.get()
            with self._lock:
                record = self._tasks.get(task_id)
                runnable = record is not None and record.status == "queued"
                timer: threading.Timer | None = None
                if runnable:
                    assert record is not None
                    record.status = "working"
                    record.last_updated_at = _timestamp()
                    if math.isfinite(self._timeout):
                        timer = threading.Timer(
                            self._timeout, self._on_timeout, args=(task_id,)
                        )
                        timer.daemon = True
                        timer.start()
                    self._active[task_id] = timer
            if not runnable:
                continue
            assert record is not None
            self._notify(record)
            try:
                outcome = record.execute(record) if record.execute is not None else TaskOutcome(
                    status="failed",
                    error={"type": "execution_error", "message": "no executor registered"},
                )
            except Exception as error:
                outcome = TaskOutcome(
                    status="failed",
                    error={
                        "type": "execution_error",
                        "message": str(error) or _DEFAULT_EXECUTION_FAILURE_MESSAGE,
                    },
                )
            self._finish(task_id, outcome)

    def _finish(self, task_id: str, outcome: TaskOutcome) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            timer = self._active.pop(task_id, None)
            if timer is not None:
                timer.cancel()
            if record is not None and record.status == "working":
                record.last_updated_at = _timestamp()
                if outcome.status == "failed":
                    record.status = "failed"
                    record.error = outcome.error or {
                        "type": "execution_error",
                        "message": _DEFAULT_EXECUTION_FAILURE_MESSAGE,
                    }
                    if outcome.result:
                        record.result = outcome.result
                else:
                    record.status = "completed"
                    record.result = outcome.result
            snapshot = record
        if snapshot is not None:
            self._notify(snapshot)
        with self._idle:
            self._idle.notify_all()

    def _on_timeout(self, task_id: str) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if record is None or record.status != "working":
                return
            record.status = "failed"
            record.error = {
                "type": "timeout",
                "message": f"Timed out after {self._timeout}s",
            }
            record.last_updated_at = _timestamp()
            record.cancel_signal.abort(record.error["message"])
            snapshot = record
        self._notify(snapshot)
        with self._idle:
            self._idle.notify_all()

    def _notify(self, record: BackgroundTaskRecord) -> None:
        if self._on_task_updated is None:
            return
        try:
            self._on_task_updated(record)
        except Exception as error:
            logger.warning(
                "task_id=<%s>, error=<%s> | background task update notification failed",
                record.task_id,
                error,
            )
