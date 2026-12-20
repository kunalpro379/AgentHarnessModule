"""Hybrid rank fusion (Reciprocal Rank Fusion & Weighted Linear Fusion)."""
from __future__ import annotations

from typing import Dict, List

from Agents.RAG.Domain.models import KnowledgeChunk, RetrievalResult


class HybridRankFuser:
    """Combines lexical BM25 and dense semantic vector scores across query variants."""

    def __init__(
        self,
        *,
        mode: str = "rrf",
        bm25_weight: float = 0.45,
        semantic_weight: float = 0.55,
        rrf_k: int = 60,
    ) -> None:
        self.mode = mode.lower()
        self.bm25_weight = bm25_weight
        self.semantic_weight = semantic_weight
        self.rrf_k = max(1, rrf_k)

    def fuse(
        self,
        *,
        chunks: Dict[str, KnowledgeChunk],
        bm25_runs: List[Dict[str, float]],
        semantic_runs: List[Dict[str, float]],
    ) -> List[RetrievalResult]:
        if not chunks:
            return []

        best_bm25: Dict[str, float] = {cid: 0.0 for cid in chunks}
        best_sem: Dict[str, float] = {cid: 0.0 for cid in chunks}
        for run in bm25_runs:
            for cid, sc in run.items():
                if cid in best_bm25:
                    best_bm25[cid] = max(best_bm25[cid], float(sc))
        for run in semantic_runs:
            for cid, sc in run.items():
                if cid in best_sem:
                    best_sem[cid] = max(best_sem[cid], float(sc))

        if self.mode == "weighted":
            results = [
                RetrievalResult(
                    chunk=c,
                    score=round(self.bm25_weight * best_bm25[cid] + self.semantic_weight * best_sem[cid], 4),
                    bm25_score=round(best_bm25[cid], 4),
                    semantic_score=round(best_sem[cid], 4),
                )
                for cid, c in chunks.items()
                if (best_bm25[cid] > 0.0 or best_sem[cid] > 0.0)
            ]
            results.sort(key=lambda r: r.score, reverse=True)
            return results

        # Reciprocal Rank Fusion (RRF) across all lexical and semantic ranked lists
        rrf_scores: Dict[str, float] = {cid: 0.0 for cid in chunks}
        for run in bm25_runs:
            ranked = sorted(
                ((cid, sc) for cid, sc in run.items() if sc > 0.0 and cid in chunks),
                key=lambda x: x[1],
                reverse=True,
            )
            for rank, (cid, _) in enumerate(ranked, start=1):
                rrf_scores[cid] += self.bm25_weight / (self.rrf_k + rank)

        for run in semantic_runs:
            ranked = sorted(
                ((cid, sc) for cid, sc in run.items() if sc > 0.0 and cid in chunks),
                key=lambda x: x[1],
                reverse=True,
            )
            for rank, (cid, _) in enumerate(ranked, start=1):
                rrf_scores[cid] += self.semantic_weight / (self.rrf_k + rank)

        max_rrf = max(rrf_scores.values(), default=0.0)
        if max_rrf <= 0.0:
            return []

        results = []
        for cid, raw in rrf_scores.items():
            if raw <= 0.0:
                continue
            # Normalize RRF into [0, 1] blended lightly with raw cosine/bm25 magnitude
            norm_rrf = raw / max_rrf
            blended = 0.65 * norm_rrf + 0.35 * (self.bm25_weight * best_bm25[cid] + self.semantic_weight * best_sem[cid])
            results.append(
                RetrievalResult(
                    chunk=chunks[cid],
                    score=round(blended, 4),
                    bm25_score=round(best_bm25[cid], 4),
                    semantic_score=round(best_sem[cid], 4),
                )
            )
        results.sort(key=lambda r: r.score, reverse=True)
        return results
