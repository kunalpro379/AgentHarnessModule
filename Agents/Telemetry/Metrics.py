from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Trace:
    name: str
    parent_id: str | None = None
    start_time: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    children: list["Trace"] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    end_time: float | None = None

    def end(self, end_time: float | None = None) -> None:
        self.end_time = end_time if end_time is not None else time.time()

    @property
    def duration_s(self) -> float:
        return (self.end_time or time.time()) - (self.start_time or time.time())

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "parent_id": self.parent_id,
                "start": self.start_time, "end": self.end_time,
                "duration_s": round(self.duration_s, 4),
                "metadata": self.metadata,
                "children": [c.to_dict() for c in self.children]}


class Counter:
    def __init__(self, name: str) -> None:
        self.name = name
        self._value = 0
        self._lock = threading.Lock()

    def add(self, amount: float = 1.0, attributes: dict | None = None) -> None:
        with self._lock:
            self._value += amount

    @property
    def value(self) -> float:
        return self._value


class Histogram:
    def __init__(self, name: str) -> None:
        self.name = name
        self._values: list[float] = []
        self._lock = threading.Lock()

    def record(self, value: float, attributes: dict | None = None) -> None:
        with self._lock:
            self._values.append(float(value))

    @property
    def count(self) -> int:
        return len(self._values)

    @property
    def stats(self) -> dict[str, float]:
        with self._lock:
            vals = list(self._values)
        if not vals:
            return {"count": 0}
        vals.sort()
        return {"count": len(vals), "sum": sum(vals),
                "min": vals[0], "max": vals[-1],
                "mean": sum(vals) / len(vals),
                "p50": vals[len(vals) // 2],
                "p95": vals[min(len(vals) - 1, int(len(vals) * 0.95))]}


class MetricsCollector:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, Counter] = {}
        self._histograms: dict[str, Histogram] = {}
        self.traces: list[Trace] = []
        self._trace_by_id: dict[str, Trace] = {}

    def counter(self, name: str) -> Counter:
        with self._lock:
            return self._counters.setdefault(name, Counter(name))

    def histogram(self, name: str) -> Histogram:
        with self._lock:
            return self._histograms.setdefault(name, Histogram(name))

    def trace(self, name: str, parent_id: str | None = None,
              metadata: dict | None = None) -> Trace:
        parent = self._trace_by_id.get(parent_id) if parent_id else None
        t = Trace(name=name, parent_id=parent_id,
                  start_time=time.time(), metadata=dict(metadata or {}))
        if parent is not None:
            parent.children.append(t)
        else:
            self.traces.append(t)
        self._trace_by_id[t.id] = t
        return t

    def finish_trace(self, trace: Trace) -> None:
        trace.end()

    def summary(self) -> dict[str, Any]:
        with self._lock:
            counters = {n: c.value for n, c in self._counters.items()}
            histograms = {n: h.stats for n, h in self._histograms.items()}
        return {"counters": counters, "histograms": histograms,
                "traces": len(self.traces)}
