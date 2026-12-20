"""Interval-trigger scheduler for persisted automations.

Daemon thread; every ``tick_s`` seconds scans ``.agents/automations/*.json``
for specs with ``schedule.enabled=true`` and runs those whose
``state.last_run`` is older than ``interval_seconds``.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from Agents.Agents.AutomationBuilder import store
from Agents.Agents.AutomationBuilder.runner import AutomationRunner

if TYPE_CHECKING:
    from Agents.LLM.Model import ModelProvider


def _parse_ts(value: Any) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except Exception:
        return None


class AutomationScheduler:
    def __init__(self, workspace: str | Path,
                 model: "ModelProvider | None" = None,
                 model_name: str | None = None,
                 console=None,
                 tick_s: float = 30.0) -> None:
        self.workspace = Path(workspace).resolve()
        self._model = model
        self._model_name = model_name
        self.console = console
        self.tick_s = max(5.0, float(tick_s))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._running: set[str] = set()
        self._runner: AutomationRunner | None = None

    # ---------------------------------------------------------- lifecycle

    @property
    def runner(self) -> AutomationRunner:
        if self._runner is None:
            self._runner = AutomationRunner(
                self.workspace, model=self._model,
                model_name=self._model_name, console=self.console)
        return self._runner

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="automation-scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)
            self._thread = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ---------------------------------------------------------- loop

    def _loop(self) -> None:
        while not self._stop.wait(self.tick_s):
            try:
                self.tick()
            except Exception as exc:
                self._log(f"scheduler tick error: {exc}")

    def tick(self) -> list[str]:
        """Run one scan; returns names that were executed."""
        ran: list[str] = []
        for name, spec in store.list_all(self.workspace).items():
            sched = spec.schedule or {}
            if not sched.get("enabled"):
                continue
            try:
                interval = int(sched.get("interval_seconds", 0))
            except (TypeError, ValueError):
                continue
            if interval <= 0:
                continue
            state = store.get_state(name, self.workspace)
            last = _parse_ts(state.get("last_run"))
            now = time.time()
            if last is not None and (now - last) < interval:
                continue
            with self._lock:
                if name in self._running:
                    continue
                self._running.add(name)
            try:
                self._log(f"scheduled run: {name}")
                result = self.runner.run(name)
                self._log(
                    f"scheduled {name}: {result.status} "
                    f"({result.elapsed_s}s) {result.error}")
                ran.append(name)
            except Exception as exc:
                self._log(f"scheduled {name} failed: {exc}")
            finally:
                with self._lock:
                    self._running.discard(name)
        return ran

    # ---------------------------------------------------------- status

    def status(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        now = time.time()
        for name, spec in store.list_all(self.workspace).items():
            sched = spec.schedule or {}
            enabled = bool(sched.get("enabled"))
            try:
                interval = int(sched.get("interval_seconds", 0))
            except (TypeError, ValueError):
                interval = 0
            state = store.get_state(name, self.workspace)
            last = _parse_ts(state.get("last_run"))
            next_due = (last + interval) if (last and interval > 0) else None
            rows.append({
                "name": name,
                "enabled": enabled,
                "interval_seconds": interval,
                "last_run": state.get("last_run"),
                "last_status": state.get("last_status"),
                "next_due_in_s": (max(0, int(next_due - now))
                                  if next_due else None),
                "running": name in self._running,
            })
        return rows

    def _log(self, msg: str) -> None:
        if self.console is not None:
            try:
                self.console.dim(f"  [scheduler] {msg}")
            except Exception:
                pass
