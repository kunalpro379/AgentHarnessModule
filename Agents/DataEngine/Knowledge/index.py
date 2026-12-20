"""Knowledge side of the engine: text chunks and dataset/column descriptions (never raw table rows).

`KnowledgeSink` is the plug point for the existing RAG stack (chunker, embeddings, Qdrant).
`LocalKnowledgeIndex` is a dependency-free BM25 index with tenant filtering, used for dataset discovery
and as a default sink; every hit carries source_id, page and tenant_id so citations and ACLs work.
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Protocol, runtime_checkable

_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> List[str]:
    return _TOKEN.findall((text or "").lower())


@dataclass
class KnowledgeChunk:
    tenant_id: str
    source_id: str
    kind: str                 # text | dataset | column | metric
    text: str
    page: int | None = None
    ref: str = ""             # dataset name / column ref for kind != text
    extra: Dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class KnowledgeSink(Protocol):
    def add_chunks(self, chunks: List[KnowledgeChunk]) -> None: ...


class LocalKnowledgeIndex:
    def __init__(self) -> None:
        self._chunks: List[KnowledgeChunk] = []
        self._tf: List[Counter] = []
        self._lock = threading.RLock()

    def add_chunks(self, chunks: List[KnowledgeChunk]) -> None:
        with self._lock:
            for c in chunks:
                if not c.tenant_id:
                    raise ValueError("chunk without tenant_id")
                self._chunks.append(c)
                self._tf.append(Counter(tokenize(c.text + " " + c.ref)))

    def remove_source(self, tenant_id: str, source_id: str) -> int:
        with self._lock:
            keep = [(c, t) for c, t in zip(self._chunks, self._tf)
                    if not (c.tenant_id == tenant_id and c.source_id == source_id)]
            removed = len(self._chunks) - len(keep)
            self._chunks = [c for c, _ in keep]
            self._tf = [t for _, t in keep]
            return removed

    def count(self, tenant_id: str | None = None) -> int:
        with self._lock:
            return sum(1 for c in self._chunks if tenant_id is None or c.tenant_id == tenant_id)

    def search(self, tenant_id: str, query: str, top_k: int = 5, kinds: tuple | None = None) -> List[Dict[str, Any]]:
        q = tokenize(query)
        if not q:
            return []
        with self._lock:
            idx = [i for i, c in enumerate(self._chunks)
                   if c.tenant_id == tenant_id and (kinds is None or c.kind in kinds)]
            if not idx:
                return []
            n = len(idx)
            avg = sum(sum(self._tf[i].values()) for i in idx) / n or 1.0
            df = Counter()
            for i in idx:
                for term in set(q):
                    if self._tf[i].get(term):
                        df[term] += 1
            scored = []
            for i in idx:
                tf, dl, s = self._tf[i], sum(self._tf[i].values()), 0.0
                for term in q:
                    f = tf.get(term, 0)
                    if not f:
                        continue
                    idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                    s += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * dl / avg))
                if s > 0:
                    scored.append((s, i))
            scored.sort(reverse=True)
            out = []
            for s, i in scored[: max(1, min(top_k, 20))]:
                c = self._chunks[i]
                out.append({"score": round(s, 4), "kind": c.kind, "source_id": c.source_id, "page": c.page,
                            "ref": c.ref, "tenant_id": c.tenant_id, "text": c.text[:600]})
            return out


def clean_text(text: str) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    return t


def chunk_text(text: str, max_chars: int = 1200, overlap: int = 120) -> List[str]:
    """Paragraph-aware chunking; very short fragments are dropped as noise."""
    paras = [clean_text(p) for p in re.split(r"\n\s*\n", text or "") if clean_text(p)]
    chunks: List[str] = []
    buf = ""
    for p in paras:
        if len(buf) + len(p) + 1 <= max_chars:
            buf = f"{buf} {p}".strip()
            continue
        if buf:
            chunks.append(buf)
        while len(p) > max_chars:
            chunks.append(p[:max_chars])
            p = p[max_chars - overlap:]
        buf = p
    if buf:
        chunks.append(buf)
    return [c for c in chunks if len(c) >= 40]
