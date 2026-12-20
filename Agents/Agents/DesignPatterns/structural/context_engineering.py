from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ContextBudget:
    """B5 Context engineering — token-budgeted compaction, offload, isolation."""

    max_tokens: int = 8000
    reserved_output: int = 1500

    @property
    def usable(self) -> int:
        return max(500, self.max_tokens - self.reserved_output)

    def estimate(self, text: str) -> int:
        return max(1, len(text) // 4)

    def compact(self, sections: dict[str, str],
                keep_order: list[str] | None = None) -> dict[str, str]:
        order = keep_order or list(sections.keys())
        remaining = self.usable
        out: dict[str, str] = {}
        for name in order:
            text = sections.get(name, "")
            cost = self.estimate(text)
            if cost <= remaining:
                out[name] = text
                remaining -= cost
            else:
                keep = max(0, remaining * 4)
                out[name] = text[:keep] + "\n...[truncated]"
                remaining = 0
        return out

    def offload(self, text: str, threshold_chars: int = 12000,
                store: dict | None = None) -> str:
        if len(text) <= threshold_chars:
            return text
        key = f"offload_{len(text)}"
        if store is not None:
            store[key] = text
        return f"[offloaded:{key} len={len(text)}]"

    def isolate(self, shared: dict[str, Any],
                allow: list[str] | None = None) -> dict[str, Any]:
        if allow is None:
            return dict(shared)
        allowed = set(allow)
        return {k: v for k, v in shared.items() if k in allowed}
