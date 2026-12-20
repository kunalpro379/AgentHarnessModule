"""Local rerankers (deterministic sentence-overlap + optional local CrossEncoder)."""
from __future__ import annotations

from typing import List, Optional

from Agents.RAG.Domain.models import RetrievalResult
from Agents.RAG.Ingestion.chunker import split_sentences
from Agents.RAG.Retrieval.embeddings import tokenize


class LexicalSentenceReranker:
    """Deterministic sentence-level overlap reranker."""

    def __init__(self, top_n: int = 4) -> None:
        self.top_n = top_n

    def rerank(
        self, query: str, results: List[RetrievalResult], top_n: Optional[int] = None
    ) -> List[RetrievalResult]:
        if not results:
            return []
        q_terms = set(tokenize(query))
        limit = top_n or self.top_n
        rescored = [
            (self._cross_score(q_terms, r.chunk.content) + 0.25 * r.score, r)
            for r in results
        ]
        rescored.sort(key=lambda item: item[0], reverse=True)
        return [
            RetrievalResult(
                chunk=r.chunk,
                score=round(new_score, 4),
                bm25_score=r.bm25_score,
                semantic_score=r.semantic_score,
            )
            for new_score, r in rescored[:limit]
        ]

    @staticmethod
    def _cross_score(q_terms: set[str], text: str) -> float:
        if not q_terms:
            return 0.0
        best = 0.0
        for sent in split_sentences(text):
            s_terms = set(tokenize(sent))
            best = max(best, len(q_terms & s_terms) / len(q_terms))
        return best


class LocalCrossEncoderReranker:
    """On-premise CrossEncoder reranker (local_files_only=True)."""

    def __init__(
        self,
        model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
        top_n: int = 4,
        local_files_only: bool = True,
    ) -> None:
        from sentence_transformers import CrossEncoder

        self.top_n = top_n
        self._model = CrossEncoder(model_name, local_files_only=local_files_only)

    def rerank(
        self, query: str, results: List[RetrievalResult], top_n: Optional[int] = None
    ) -> List[RetrievalResult]:
        if not results:
            return []
        limit = top_n or self.top_n
        pairs = [(query, r.chunk.content) for r in results]
        scores = self._model.predict(pairs)
        ranked = sorted(zip(scores, results), key=lambda item: float(item[0]), reverse=True)
        return [
            RetrievalResult(
                chunk=r.chunk,
                score=round(float(s), 4),
                bm25_score=r.bm25_score,
                semantic_score=r.semantic_score,
            )
            for s, r in ranked[:limit]
        ]
