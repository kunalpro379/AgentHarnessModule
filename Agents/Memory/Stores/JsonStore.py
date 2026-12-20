from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from Agents.Types.Memory import MemoryEntry, Metadata, SearchOptions


class JsonMemoryStore:
    name = "json"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._entries: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._entries = list(data.get("entries", []))
        except (OSError, ValueError):
            self._entries = []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"entries": self._entries},
                                        indent=2, ensure_ascii=False),
                             encoding="utf-8")

    def add(self, content: str, metadata: Metadata | None = None) -> MemoryEntry:
        entry = {"id": uuid.uuid4().hex[:12], "content": content,
                 "metadata": dict(metadata or {}), "created": time.time()}
        self._entries.append(entry)
        self._save()
        return MemoryEntry(content=content, store_name=self.name,
                           metadata=entry["metadata"] | {"id": entry["id"]})

    def search(self, query: str, options: SearchOptions | None = None
               ) -> list[MemoryEntry]:
        opts = options or {}
        limit = int(opts.get("max_search_results")
                    or opts.get("top_k") or 10)
        q = (query or "").lower()
        scored = []
        for e in self._entries:
            text = (e.get("content", "") + " " +
                    json.dumps(e.get("metadata", {}), default=str)).lower()
            score = sum(1 for tok in q.split() if tok and tok in text)
            scored.append((score, e))
        scored.sort(key=lambda x: (-x[0], -x[1].get("created", 0)))
        return [MemoryEntry(content=e["content"], store_name=self.name,
                            metadata=e.get("metadata", {}) | {"id": e["id"]})
                for _, e in scored[:limit] if _ > 0 or not q]

    def remove(self, entry_id: str) -> bool:
        before = len(self._entries)
        self._entries = [e for e in self._entries if e.get("id") != entry_id]
        if len(self._entries) != before:
            self._save()
            return True
        return False
