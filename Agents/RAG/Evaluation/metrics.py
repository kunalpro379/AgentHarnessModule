"""Information retrieval & groundedness metrics (Faithfulness, Relevancy, Precision, Recall@K, MRR, NDCG)."""
from __future__ import annotations

import math
from typing import List

from Agents.RAG.Domain.models import RetrievalResult
from Agents.RAG.Retrieval.embeddings import tokenize


def jaccard(a: List[str], b: List[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def faithfulness_score(answer: str, contexts: List[RetrievalResult]) -> float:
    ctx_text = " ".join(r.chunk.content for r in contexts)
    ans_terms = set(tokenize(answer))
    ctx_terms = set(tokenize(ctx_text))
    if not ans_terms:
        return 0.0
    return len(ans_terms & ctx_terms) / len(ans_terms)


def answer_relevancy_score(answer: str, expected_answer: str) -> float:
    return jaccard(tokenize(answer), tokenize(expected_answer))


def context_precision_score(contexts: List[RetrievalResult], expected_answer: str) -> float:
    expected_terms = tokenize(expected_answer)
    if not contexts:
        return 0.0
    return max(jaccard(tokenize(r.chunk.content), expected_terms) for r in contexts)


def recall_at_k_score(retrieved_chunk_ids: List[str], target_chunk_id: str) -> float:
    return 1.0 if target_chunk_id in retrieved_chunk_ids else 0.0


def mrr_score(retrieved_chunk_ids: List[str], target_chunk_id: str) -> float:
    for rank, cid in enumerate(retrieved_chunk_ids, start=1):
        if cid == target_chunk_id:
            return 1.0 / rank
    return 0.0


def ndcg_at_k_score(retrieved_chunk_ids: List[str], target_chunk_id: str) -> float:
    for rank, cid in enumerate(retrieved_chunk_ids, start=1):
        if cid == target_chunk_id:
            return 1.0 / math.log2(rank + 1)
    return 0.0
