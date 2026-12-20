"""RAG pipeline — library-owned ingestion + retrieval.

Ingest:   load → clean → chunk → embed → upsert into VectorStore
Query:    embed query → retrieve top_k → (optional) rerank → stuff into prompt
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, AsyncIterator

if TYPE_CHECKING:
    from Agents.Core.config import RAGConfig
    from Databases.VectorDB.base import VectorStore
    from Services.RAG.Retrieval.chunker import Chunker
    from Services.RAG.Retrieval.retriever import Retriever


@dataclass
class IngestResult:
    docs_processed: int
    chunks_created: int
    failed: list[dict[str, str]] = field(default_factory=list)


class RAGPipeline:
    """Facade over chunker + embedder + vector store + retriever + reranker.

    Built by RAGFactory from RAGConfig; attached to AgentSpec.rag.
    """

    def __init__(
        self,
        config: "RAGConfig",
        store: "VectorStore",
        chunker: "Chunker",
        retriever: "Retriever",
        embedder: Any = None,
        reranker: Any | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.chunker = chunker
        self.retriever = retriever
        self.embedder = embedder
        self.reranker = reranker

    # ---- ingestion -----------------------------------------------------
    async def ingest_text(self, text: str, metadata: dict[str, Any] | None = None) -> IngestResult:
        """Chunk + embed + upsert a raw text blob."""
        ...

    async def ingest_file(self, path: str, loader: str = "auto") -> IngestResult:
        """Dispatch to a document loader (pdf, docx, md, html, csv...)."""
        ...

    async def ingest_stream(self, items: AsyncIterator[tuple[str, dict]]) -> IngestResult:
        """Bulk ingestion for large corpora."""
        ...

    # ---- retrieval -----------------------------------------------------
    async def retrieve(self, query: str, k: int | None = None) -> list[Any]:
        """Return ranked RetrievalResults ready for prompt stuffing."""
        ...

    async def retrieve_and_stuff(
        self, query: str, template: str | None = None
    ) -> str:
        """Retrieve + render into a context block for the prompt."""
        ...

    async def delete_document(self, doc_id: str) -> None: ...
    async def stats(self) -> dict[str, Any]: ...
