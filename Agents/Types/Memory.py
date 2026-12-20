from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, TypedDict

Metadata = dict[str, Any]


@dataclass
class MemoryEntry:
    content: str
    store_name: str | None = None
    metadata: Metadata | None = None


class SearchOptions(TypedDict, total=False):
    max_search_results: int
    query: str
    top_k: int


class MemoryStore(Protocol):
    name: str

    def add(self, content: str, metadata: Metadata | None = None) -> MemoryEntry: ...

    def search(self, query: str, options: SearchOptions | None = None
               ) -> list[MemoryEntry]: ...

    def remove(self, entry_id: str) -> bool: ...
