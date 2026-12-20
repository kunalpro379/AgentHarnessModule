"""VectorStoreRegistry — name → factory lookup (Registry pattern).

Config says `vector_store: "qdrant"`; the registry resolves the adapter
class and calls it with connection params from agentverse.yaml.
"""
from __future__ import annotations

from typing import Any, Callable

from Databases.VectorDB.base import VectorStore

StoreFactory = Callable[..., VectorStore]


class VectorStoreRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, StoreFactory] = {}
        self._instances: dict[str, VectorStore] = {}

    def register(self, key: str, factory: StoreFactory) -> None:
        """factory(**conn_params) -> VectorStore instance."""
        ...

    def get(self, key: str, **conn_params: Any) -> VectorStore:
        """Return a cached instance for identical conn params."""
        ...

    def keys(self) -> list[str]: ...
    async def close_all(self) -> None: ...
