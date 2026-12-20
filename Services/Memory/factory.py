"""MemoryFactory — resolves MemoryConfig keys into live BaseMemory objects.

Factory Method pattern. Also wires semantic recall to the agent's
embedder/vector store when RAGConfig is present.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from Services.Memory.memory import BaseMemory

if TYPE_CHECKING:
    from Agents.Core.config import MemoryConfig
    from Agents.Core.container import Container


class MemoryFactory:
    def __init__(self, container: "Container") -> None:
        self.container = container
        self._short_term: dict[str, type] = {}
        self._long_term: dict[str, type] = {}

    def register_short_term(self, key: str, cls: type) -> None: ...
    def register_long_term(self, key: str, cls: type) -> None: ...

    async def create(self, cfg: "MemoryConfig") -> dict[str, BaseMemory]:
        """Return {'short_term': ..., 'long_term': ..., 'episodic': ...}
        containing only the backends the config enables."""
        ...
