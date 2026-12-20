from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import PatternResult, now_ms

TriggerFn = Callable[[dict[str, Any]], Any]


class EventTriggerBus:
    """D4 Event-driven triggers — schedule/webhook/callback sources -> runs."""

    name = "event_trigger_bus"

    def __init__(self):
        self._handlers: dict[str, list[TriggerFn]] = {}
        self._timers: dict[str, threading.Timer] = {}
        self.fired: list[dict[str, Any]] = []

    def on(self, event: str, fn: TriggerFn) -> None:
        self._handlers.setdefault(event, []).append(fn)

    def emit(self, event: str, payload: dict[str, Any] | None = None) -> PatternResult:
        data = payload or {}
        rec = {"event": event, "payload": data, "ts": now_ms()}
        self.fired.append(rec)
        results = []
        for fn in self._handlers.get(event, []):
            try:
                results.append(fn(data))
            except Exception as exc:
                results.append({"error": str(exc)})
        return PatternResult(success=True, output=results, steps=[rec])

    def schedule(self, event: str, interval_seconds: float,
                 payload: dict[str, Any] | None = None) -> str:
        timer_id = f"{event}_{int(time.time()*1000)}"

        def _fire():
            self.emit(event, payload or {})
            t = threading.Timer(interval_seconds, _fire)
            t.daemon = True
            self._timers[timer_id] = t
            t.start()

        t = threading.Timer(interval_seconds, _fire)
        t.daemon = True
        self._timers[timer_id] = t
        t.start()
        return timer_id

    def cancel(self, timer_id: str) -> None:
        t = self._timers.pop(timer_id, None)
        if t:
            t.cancel()

    def webhook(self, event: str) -> Callable[[dict], dict]:
        def _endpoint(body: dict) -> dict:
            res = self.emit(event, body)
            return {"success": res.success, "output": res.output}
        return _endpoint

    def run(self, event: str, payload: dict[str, Any] | None = None,
            **kwargs: Any) -> PatternResult:
        return self.emit(event, payload)
