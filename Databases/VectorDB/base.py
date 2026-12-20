"""VectorStore port — every vector DB adapter implements this.

Adapters live in `vectordb/adapters/` and register themselves into
VectorStoreRegistry under a string key ("qdrant", "chroma", "pgvector",
"pinecone", "weaviate", "milvus", "faiss-local", ...).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class VectorRecord:
    id: str
    vector: list[float] | None = None     # None when store embeds itself
    payload: dict[str, Any] = field(default_factory=dict)
    text: str | None = None               # raw text if store doesn't embed


@dataclass
class VectorQuery:
    vector: list[float] | None = None
    text: str | None = None               # for stores with built-in embedding
    k: int = 5
    filters: dict[str, Any] = field(default_factory=dict)
    score_threshold: float | None = None


class VectorStore(Protocol):
    """Port interface. All methods async; batch variants preferred."""

    name: str

    async def upsert(self, records: list[VectorRecord]) -> None: ...
    async def upsert_batch(self, records: list[VectorRecord]) -> None:
        """Default: chunked upsert. Adapters may override."""
        ...
    async def query(self, q: VectorQuery) -> list[tuple[VectorRecord, float]]:
        """Return (record, score) pairs ranked desc."""
        ...
    async def delete(self, ids: list[str]) -> None: ...
    async def delete_where(self, filters: dict[str, Any]) -> None: ...
    async def count(self, filters: dict[str, Any] | None = None) -> int: ...
    async def ping(self) -> bool: ...
    async def close(self) -> None: ...


# ---------------------------------------------------------------------------
# Adapter stubs — each wraps a third-party client. Implementations deferred.
# ---------------------------------------------------------------------------

class QdrantStore:
    name = "qdrant"
    def __init__(self, url: str, api_key: str | None = None,
                 collection: str = "default", dim: int = 1536) -> None: ...


class ChromaStore:
    name = "chroma"
    def __init__(self, path: str | None = None, host: str | None = None,
                 collection: str = "default") -> None: ...


class PgVectorStore:
    name = "pgvector"
    def __init__(self, dsn: str, table: str = "embeddings",
                 embedding_dim: int = 1536) -> None: ...


class PineconeStore:
    name = "pinecone"
    def __init__(self, api_key: str, index: str, namespace: str = "default") -> None: ...


class WeaviateStore:
    name = "weaviate"
    def __init__(self, url: str, api_key: str | None, class_name: str) -> None: ...


class FaissLocalStore:
    """In-process FAISS index — zero infra, good for dev/small corpora."""
    name = "faiss-local"
    def __init__(self, dim: int = 1536, index_type: str = "flat") -> None: ...
