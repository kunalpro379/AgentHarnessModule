from __future__ import annotations

import json
import math
import re
from typing import Any

from Agents.Agents.DesignPatterns._base import PatternResult, bounded, now_ms

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").lower()))


def _tool_text(tool: dict) -> str:
    return " ".join(str(tool.get(k, "")) for k in
                    ("name", "description", "title")).lower()


class ToolSelector:
    """B3 Semantic tool selection — return only top-k relevant tool schemas."""

    name = "tool_selection"

    def __init__(self, tools: list[dict], top_k: int = 8):
        self.tools = tools or []
        self.top_k = bounded(top_k, 1, 50, 8)
        self._index = [
            (_tokens(_tool_text(t) + " " + json.dumps(
                t.get("parameters") or t.get("input_schema") or {},
                ensure_ascii=False).lower()), t)
            for t in self.tools
        ]

    def select(self, task: str) -> list[dict]:
        if len(self.tools) <= self.top_k:
            return list(self.tools)
        q = _tokens(task)
        if not q:
            return list(self.tools[: self.top_k])
        scored = []
        for toks, tool in self._index:
            if not toks:
                continue
            overlap = len(q & toks)
            if overlap == 0:
                continue
            idf = math.log(1 + len(self._index) / (1 + overlap))
            scored.append((overlap * idf, tool))
        scored.sort(key=lambda x: -x[0])
        picked = [t for _, t in scored[: self.top_k]]
        if len(picked) < self.top_k:
            seen = {id(t) for t in picked}
            picked += [t for t in self.tools if id(t) not in seen][: self.top_k - len(picked)]
        return picked

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        selected = self.select(task)
        return PatternResult(
            success=True,
            output=selected,
            steps=[{"kind": "select", "count": len(selected),
                    "from": len(self.tools), "ts": now_ms()}],
            metadata={"selected_names": [t.get("name") for t in selected]},
        )
