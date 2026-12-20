from __future__ import annotations

import json
from pathlib import Path

from .EventLog import Event


def _short(v, n: int = 80) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[:n - 3] + "..."


def render_event(ev: Event) -> str:
    d = ev.data
    if ev.type == "UserMessage":
        return f"[{ev.seq:>3}] step {ev.step:<3} UserMessage   {d.get('kind', 'task')}\n      {_short(d.get('content', ''))}"
    if ev.type == "ModelResponse":
        calls = ", ".join(c["name"] for c in d.get("tool_calls", [])) or "(final answer)"
        ctx = ""
        if d.get("context"):
            ctx = f"  [context ~{sum(d['context'].values())} tok]"
        return (f"[{ev.seq:>3}] step {ev.step:<3} ModelResponse {_short(d.get('text', ''), 60)!r} -> {calls}{ctx}")
    if ev.type == "ToolCall":
        return f"[{ev.seq:>3}] step {ev.step:<3} ToolCall      {d.get('name')}({_short(d.get('arguments', {}), 60)})"
    if ev.type == "ToolResult":
        mark = "ERROR " if d.get("is_error") else ""
        return f"[{ev.seq:>3}] step {ev.step:<3} ToolResult    {mark}{d.get('name')}\n      {_short(d.get('content', ''), 200)}"
    if ev.type == "Approval":
        return (f"[{ev.seq:>3}] step {ev.step:<3} Approval      {d.get('name')} risk={d.get('risk')} "
                f"allowed={d.get('allowed')} ({d.get('reason', '')})")
    if ev.type == "Compaction":
        return (f"[{ev.seq:>3}] step {ev.step:<3} Compaction    dropped={d.get('dropped_messages')} "
                f"tokens {d.get('tokens_before')} -> {d.get('tokens_after')}")
    if ev.type == "Checkpoint":
        return f"[{ev.seq:>3}] step {ev.step:<3} Checkpoint    {d.get('label', '')} {_short(d.get('sha', ''), 12)}"
    if ev.type == "Final":
        return f"[{ev.seq:>3}] step {ev.step:<3} Final         {_short(d.get('text', ''), 120)}"
    if ev.type == "Error":
        return f"[{ev.seq:>3}] step {ev.step:<3} Error         {d.get('kind', '')}: {_short(d.get('message', ''), 120)}"
    if ev.type == "Patch":
        return f"[{ev.seq:>3}] step {ev.step:<3} Patch         {d.get('path', '')}"
    if ev.type == "TestResult":
        return f"[{ev.seq:>3}] step {ev.step:<3} TestResult    {d.get('status', '')}"
    return f"[{ev.seq:>3}] step {ev.step:<3} {ev.type:<14} {_short(d, 100)}"


def replay(path: str | Path, limit: int | None = None) -> list[str]:
    events: list[Event] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            events.append(Event(d["seq"], d["step"], d["t"], d["type"], d.get("data", {})))
    if limit:
        events = events[:limit]
    return [render_event(e) for e in events]
