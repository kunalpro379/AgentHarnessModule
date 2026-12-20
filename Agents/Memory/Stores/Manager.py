from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from Agents.Types.Memory import MemoryEntry, Metadata, SearchOptions


class MemoryStoreManager:
    """Loads and manages named MemoryStore backends from
    <state_dir>/memory/stores.json:

    {"stores": {"notes": {"type": "json", "path": "notes.json"},
                "docs":  {"type": "file", "dir": "docs"}}}
    Paths are relative to the memory directory.
    """

    def __init__(self, memory_dir: str | Path) -> None:
        self.memory_dir = Path(memory_dir)
        self.stores: dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        cfg_path = self.memory_dir / "stores.json"
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for name, spec in (data.get("stores") or {}).items():
            if not isinstance(spec, dict):
                continue
            try:
                self.stores[name] = self._build(name, spec)
            except Exception:
                continue

    def _build(self, name: str, spec: dict[str, Any]):
        kind = str(spec.get("type", "json")).lower()
        if kind == "file":
            from .FileStore import FileMemoryStore
            target = spec.get("dir") or f"stores/{name}"
            return FileMemoryStore(self.memory_dir / str(target))
        from .JsonStore import JsonMemoryStore
        target = spec.get("path") or f"stores/{name}.json"
        return JsonMemoryStore(self.memory_dir / str(target))

    @property
    def names(self) -> list[str]:
        return sorted(self.stores)

    def add(self, store: str, content: str,
            metadata: Metadata | None = None) -> MemoryEntry:
        if store not in self.stores:
            raise KeyError(f"unknown store {store!r}; available: {self.names}")
        entry = self.stores[store].add(content, metadata)
        entry.store_name = store
        return entry

    def search(self, query: str, stores: list[str] | None = None,
               options: SearchOptions | None = None) -> list[MemoryEntry]:
        wanted = stores or self.names
        out: list[MemoryEntry] = []
        for key in wanted:
            store = self.stores.get(key)
            if store is None:
                continue
            try:
                for entry in store.search(query, options):
                    entry.store_name = key
                    out.append(entry)
            except Exception:
                logging.getLogger(__name__).warning("memory store search failed: %s", name, exc_info=True)
                continue
        limit = int((options or {}).get("max_search_results")
                    or (options or {}).get("top_k") or 20)
        return out[:limit]

    def remove(self, store: str, entry_id: str) -> bool:
        s = self.stores.get(store)
        return bool(s and s.remove(entry_id))
