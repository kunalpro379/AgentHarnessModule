"""Maximal Marginal Relevance (MMR) diversity selector."""
from __future__ import annotations

import math
from typing import List

from Agents.RAG.Domain.models import RetrievalResult
from Agents.RAG.Domain.protocols import Embedder


def _cosine(a: List[float], b: List[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, sum(x * y for x, y in zip(a, b)) / (na * nb))


class MaximalMarginalRelevance:
    """Re-selects top candidates balancing query relevance against inter-chunk redundancy."""

    def __init__(self, embedder: Embedder, mmr_lambda: float = 0.75) -> None:
        self.embedder = embedder
        self.mmr_lambda = mmr_lambda

    def select(self, candidates: List[RetrievalResult], limit: int) -> List[RetrievalResult]:
        if len(candidates) <= 1 or self.mmr_lambda >= 0.99:
            return candidates[:limit]
        vecs = self.embedder.embed_batch([r.chunk.content for r in candidates])
        picked: List[int] = []
        remaining = list(range(len(candidates)))
        while remaining and len(picked) < limit:
            best_i = None
            best_val = -1e9
            for idx in remaining:
                redundancy = max((_cosine(vecs[idx], vecs[p]) for p in picked), default=0.0)
                val = self.mmr_lambda * candidates[idx].score - (1.0 - self.mmr_lambda) * redundancy
                if val > best_val:
                    best_val = val
                    best_i = idx
            if best_i is None:
                break
            picked.append(best_i)
            remaining.remove(best_i)
        return [candidates[i] for i in picked]
