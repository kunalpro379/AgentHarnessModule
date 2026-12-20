from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator


@dataclass
class Span:
    kind: str
    name: str
    step: int
    duration_s: float = 0.0
    ok: bool = True
    error: str = ""
    extra: dict = field(default_factory=dict)


class Tracer:
    def __init__(self):
        self.spans: list[Span] = []

    @contextmanager
    def span(self, kind: str, name: str, step: int) -> Iterator[Span]:
        s = Span(kind, name, step)
        t0 = time.perf_counter()
        try:
            yield s
        except Exception as e:
            s.ok, s.error = False, f"{type(e).__name__}: {e}"
            raise
        finally:
            s.duration_s = time.perf_counter() - t0
            self.spans.append(s)

    def summary(self) -> dict:
        model_calls = [s for s in self.spans if s.kind == "model"]
        tool_calls = [s for s in self.spans if s.kind == "tool"]
        by_tool: dict[str, dict] = {}
        for s in tool_calls:
            row = by_tool.setdefault(s.name, {"calls": 0, "fail": 0, "latency": 0.0})
            row["calls"] += 1
            row["fail"] += 0 if s.ok else 1
            row["latency"] += s.duration_s
        usage = {"prompt": 0, "completion": 0}
        for s in model_calls:
            u = s.extra.get("usage") or {}
            usage["prompt"] += u.get("prompt", 0)
            usage["completion"] += u.get("completion", 0)
        return {
            "model_calls": len(model_calls),
            "model_latency_s": sum(s.duration_s for s in model_calls),
            "tool_calls": len(tool_calls),
            "tool_latency_s": sum(s.duration_s for s in tool_calls),
            "prompt_tokens": usage["prompt"],
            "completion_tokens": usage["completion"],
            "failures": sum(1 for s in self.spans if not s.ok),
            "retries": sum(1 for s in self.spans if s.extra.get("retry")),
            "by_tool": by_tool,
        }

    def render_summary(self) -> str:
        s = self.summary()
        lines = [
            f"model calls {s['model_calls']:>10}   latency {s['model_latency_s']:>10.3f}s",
            f"tool calls  {s['tool_calls']:>10}   latency {s['tool_latency_s']:>10.3f}s",
            f"prompt tokens {s['prompt_tokens']:>8}   completion tokens {s['completion_tokens']}",
            f"retries     {s['retries']:>10}   failures {s['failures']}",
            "",
            f"{'tool':<24} {'calls':>6} {'fail':>5} {'latency':>10}",
        ]
        for name, row in sorted(s["by_tool"].items(), key=lambda kv: -kv[1]["latency"]):
            lines.append(f"{name:<24} {row['calls']:>6} {row['fail']:>5} {row['latency']:>10.3f}s")
        return "\n".join(lines)
