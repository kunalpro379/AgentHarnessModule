"""Retrieval — Strategy pattern over search backends/methods.

  dense    — embedding similarity (default; needs embedder + vector store)
  bm25     — lexical (whoosh/sqlite-fts/postgres tsvector)
  hybrid   — dense + bm25 fused (RRF)
  graph    — entity-graph traversal (optional)

Reranker (optional): cross-encoder or LLM-based re-scoring of top_n.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RetrievalResult:
    doc_id: str
    text: str
    score: float
    metadata: dict[str, Any] = field(default_factory=dict)
    source: str = "dense"            # dense | bm25 | hybrid | rerank


class Retriever:
    name: str = "base"

    async def retrieve(
        self, query: str, k: int = 5, filters: dict | None = None
    ) -> list[RetrievalResult]:
        ...


class DenseRetriever(Retriever):
    name = "dense"

    def __init__(self, store: Any, embedder: Any) -> None: ...


class BM25Retriever(Retriever):
    name = "bm25"

    def __init__(self, index: Any) -> None: ...


class HybridRetriever(Retriever):
    """Runs dense + bm25, fuses with Reciprocal Rank Fusion."""
    name = "hybrid"

    def __init__(self, dense: Retriever, bm25: Retriever, rrf_k: int = 60) -> None: ...


class Reranker:
    """Re-scores the top_n candidates. Implementations: cross_encoder,
    llm_rerank, cohere_rerank, none."""

    name: str = "none"

    async def rerank(
        self, query: str, candidates: list[RetrievalResult], top_k: int
    ) -> list[RetrievalResult]:
        ...


class NoopReranker(Reranker):
    name = "none"


class CrossEncoderReranker(Reranker):
    name = "cross_encoder"
