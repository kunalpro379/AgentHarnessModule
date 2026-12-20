"""Lexical BM25 scorer over ACL-authorized chunks."""
from __future__ import annotations

import math
from collections import Counter
from typing import Dict

from Agents.RAG.Domain.models import KnowledgeChunk
from Agents.RAG.Retrieval.embeddings import tokenize


class BM25Scorer:
    """Okapi BM25 lexical scorer with min-max normalization."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b

    def score(self, query: str, chunks: Dict[str, KnowledgeChunk]) -> Dict[str, float]:
        if not chunks:
            return {}
        q_terms = tokenize(query)
        if not q_terms:
            return {cid: 0.0 for cid in chunks}

        tf_by_id: Dict[str, Counter[str]] = {
            cid: Counter(tokenize(c.content)) for cid, c in chunks.items()
        }
        df: Counter[str] = Counter()
        for tf in tf_by_id.values():
            df.update(set(tf.keys()))
        n_docs = len(chunks)
        avg_len = sum(sum(tf.values()) for tf in tf_by_id.values()) / max(1, n_docs)

        raw: Dict[str, float] = {}
        for cid, tf in tf_by_id.items():
            dlen = sum(tf.values())
            val = 0.0
            for term in q_terms:
                freq = tf[term]
                if freq == 0:
                    continue
                idf = math.log(1.0 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
                denom = freq + self.k1 * (1.0 - self.b + self.b * dlen / max(1.0, avg_len))
                val += idf * (freq * (self.k1 + 1.0)) / denom
            raw[cid] = val

        high = max(raw.values(), default=0.0)
        if high <= 0.0:
            return {cid: 0.0 for cid in chunks}
        return {cid: val / high for cid, val in raw.items()}
