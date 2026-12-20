from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from Agents.Types.Messages import Message

EVENT_TYPES = {
    "UserMessage", "ModelResponse", "ToolCall", "ToolResult", "Patch",
    "TestResult", "Approval", "Compaction", "ContextOffload", "Checkpoint", "Error", "Final",
    "BackgroundTask", "BackgroundWait", "MultiAgent", "MemorySync", "PrematureFinal",
}


@dataclass
class Event:
    seq: int
    step: int
    t: float
    type: str
    data: dict[str, Any] = field(default_factory=dict)


class EventLog:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self.events: list[Event] = []
        self.subscribers: list[Callable[[Event], None]] = []
        self._lock = threading.RLock()
        self._t0 = time.monotonic()
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("")

    def subscribe(self, fn: Callable[[Event], None]) -> Callable[[], None]:
        with self._lock:
            self.subscribers.append(fn)

        def unsubscribe() -> None:
            with self._lock:
                try:
                    self.subscribers.remove(fn)
                except ValueError:
                    pass

        return unsubscribe

    def append(self, type: str, step: int, **data: Any) -> Event:
        if type not in EVENT_TYPES:
            raise ValueError(f"unknown event type {type!r}")
        with self._lock:
            ev = Event(len(self.events), step, round(time.monotonic() - self._t0, 4), type, data)
            self.events.append(ev)
            if self.path:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(asdict(ev), ensure_ascii=False) + "\n")
            for fn in self.subscribers:
                fn(ev)
            return ev

    def load(self, path: str | Path | None = None) -> None:
        src = Path(path) if path else self.path
        if not src:
            return
        self.events = []
        for line in src.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            self.events.append(Event(d["seq"], d["step"], d["t"], d["type"], d.get("data", {})))

    def to_messages(self) -> list[Message]:
        history: list[tuple[int, Message]] = []
        for e in self.events:
            d = e.data
            if e.type == "UserMessage":
                history.append((e.seq, Message("user", d["content"])))
            elif e.type == "ModelResponse":
                from Agents.Types.Messages import ToolCall
                calls = [ToolCall(c["name"], c["arguments"], id=c.get("id", ""))
                         for c in d.get("tool_calls", [])]
                history.append((e.seq, Message("assistant", d.get("text", ""), calls)))
            elif e.type == "ToolResult":
                history.append((e.seq, Message("tool", d["content"],
                                               tool_call_id=d.get("id", ""),
                                               name=d.get("name", ""))))
            elif e.type == "Compaction":
                cut = next(i for i, (s, _) in enumerate(history) if s == d["kept_from_seq"])
                history = [(e.seq, Message("user", d["summary"]))] + history[cut:]
        return [m for _, m in history]
