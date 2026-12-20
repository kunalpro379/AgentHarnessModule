"""Protocol contracts for Advanced RAG components."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol

from Agents.RAG.Domain.models import KnowledgeQueryResponse, ParsedPage, RetrievalResult


class Embedder(Protocol):
    dim: int
    name: str

    def embed_one(self, text: str) -> List[float]: ...

    def embed_batch(self, texts: List[str]) -> List[List[float]]: ...


class DocumentParser(Protocol):
    def supports(self, suffix: str) -> bool: ...

    def parse(self, blob: bytes) -> List[ParsedPage]: ...


class VectorBackend(Protocol):
    def upsert(
        self,
        ids: List[str],
        embeddings: List[List[float]],
        documents: List[str],
        metadatas: List[Dict[str, Any]],
    ) -> None: ...

    def query(
        self,
        query_embedding: List[float],
        *,
        top_k: int,
        allowed_document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]: ...

    def delete_by_document(self, document_id: str) -> None: ...


class Reranker(Protocol):
    def rerank(
        self, query: str, results: List[RetrievalResult], top_n: Optional[int] = None
    ) -> List[RetrievalResult]: ...


class KnowledgeRetriever(Protocol):
    def retrieve(
        self,
        query: str,
        *,
        partner: Any,
        history: Optional[List[Dict[str, Any]]] = None,
        top_k: Optional[int] = None,
        today_iso: Optional[str] = None,
    ) -> KnowledgeQueryResponse: ...
