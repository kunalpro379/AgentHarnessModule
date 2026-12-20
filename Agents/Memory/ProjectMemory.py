from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


class ProjectMemory:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._items: list[dict] = []
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                self._items = json.loads(self.path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self._items = []

    def _save(self) -> None:
        self.path.write_text(json.dumps(self._items, indent=2, ensure_ascii=False),
                             encoding="utf-8")

    def remember(self, key: str, value: str, tags: list[str] | None = None) -> None:
        self._items = [i for i in self._items if i.get("key") != key]
        self._items.append({"key": key, "value": value, "tags": tags or [],
                            "t": round(time.time(), 3)})
        self._save()

    def recall(self, query: str = "", limit: int = 20) -> list[dict]:
        q = query.lower()
        hits = [i for i in self._items
                if not q or q in i["key"].lower() or q in i["value"].lower()
                or any(q in t.lower() for t in i.get("tags", []))]
        return hits[-limit:]

    def forget(self, key: str) -> bool:
        before = len(self._items)
        self._items = [i for i in self._items if i.get("key") != key]
        self._save()
        return len(self._items) != before

    def render(self, limit: int = 30) -> str:
        items = self.recall(limit=limit)
        if not items:
            return ""
        return "Project memory:\n" + "\n".join(
            f"- {i['key']}: {i['value']}" for i in items)


def memory_section(memory: ProjectMemory, run_memory: "RunMemory | None" = None,
                   limit: int = 30):
    def build(state: Any) -> str:
        parts = []
        facts = memory.render(limit=limit)
        if facts:
            parts.append(facts)
        if run_memory is not None and getattr(state, "task", ""):
            similar = run_memory.render_similar(state.task)
            if similar:
                parts.append(similar)
        return "\n\n".join(parts)
    return build
