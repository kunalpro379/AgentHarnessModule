from __future__ import annotations

import math
import re
import sqlite3
from typing import Any

from .Base import StorageSearchResult

STOP_WORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by",
    "can", "could", "did", "do", "does", "for", "from", "had", "has",
    "have", "he", "her", "his", "how", "i", "if", "in", "into", "is",
    "it", "its", "me", "my", "no", "not", "of", "on", "or", "our", "she",
    "so", "that", "the", "their", "them", "then", "there", "these", "they",
    "this", "to", "was", "we", "were", "what", "when", "where", "which",
    "who", "will", "with", "you", "your",
})

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _doc_text(key: str, data: bytes) -> str:
    try:
        return data.decode("utf-8", errors="replace")
    except Exception:
        return ""


def keyword_search(docs: dict[str, bytes], query: str,
                   max_results: int = 10) -> list[StorageSearchResult]:
    terms = [t for t in tokenize(query) if len(t) > 1 and t not in STOP_WORDS]
    scored = []
    for key, data in docs.items():
        tokens = tokenize(key + " " + _doc_text(key, data))
        score = sum(tokens.count(t) for t in terms)
        if score > 0:
            scored.append(StorageSearchResult(key=key, score=float(score),
                                              data=data))
    scored.sort(key=lambda r: -r.score)
    return scored[:max_results]


def bm25_search(docs: dict[str, bytes], query: str,
                max_results: int = 10) -> list[StorageSearchResult]:
    terms = sorted(t for t in tokenize(query)
                   if len(t) > 1 and t not in STOP_WORDS)
    if not terms:
        return []
    match_expr = " ".join(f"{t}*" for t in terms)
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE docs USING fts5(key UNINDEXED, body)")
        for key, data in docs.items():
            conn.execute("INSERT INTO docs(key, body) VALUES (?, ?)",
                         (key, _doc_text(key, data)))
        rows = conn.execute(
            "SELECT key, bm25(docs) AS rank FROM docs WHERE docs MATCH ? "
            "ORDER BY rank LIMIT ?", (match_expr, max_results)).fetchall()
        conn.close()
        out = []
        for key, rank in rows:
            score = -float(rank) if rank is not None else 0.0
            out.append(StorageSearchResult(key=key, score=score,
                                           data=docs.get(key)))
        return out
    except sqlite3.Error:
        return keyword_search(docs, query, max_results=max_results)
