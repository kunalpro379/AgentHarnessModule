"""Local Vector Store backends: Persistent ChromaDB + InMemory fallback."""
from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("Hyperflow.Finance.RAG.VectorStore")


class ChromaVectorStore:
    """100% local persistent ChromaDB vector store with metadata ACL pre-filtering."""

    def __init__(
        self,
        persist_dir: Path | str,
        collection_name: str = "investmentz_knowledge",
    ) -> None:
        import chromadb

        self.persist_dir = Path(persist_dir).resolve()
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(self.persist_dir))
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def upsert(
        self,
        ids: List[str],
        embeddings: List[List[float]],
        documents: List[str],
        metadatas: List[Dict[str, Any]],
    ) -> None:
        if not ids:
            return
        clean_metas = [
            {k: (v if isinstance(v, (str, int, float, bool)) else str(v)) for k, v in m.items()}
            for m in metadatas
        ]
        self.collection.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=clean_metas)

    def query(
        self,
        query_embedding: List[float],
        *,
        top_k: int = 10,
        allowed_document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        if allowed_document_ids is not None and len(allowed_document_ids) == 0:
            return []
        count = self.collection.count()
        if count == 0:
            return []

        kwargs: Dict[str, Any] = {
            "query_embeddings": [query_embedding],
            "n_results": min(max(1, top_k), count),
            "include": ["metadatas", "distances", "documents"],
        }
        if allowed_document_ids:
            kwargs["where"] = {"document_id": {"$in": allowed_document_ids}}

        res = self.collection.query(**kwargs)
        ids = (res.get("ids") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]

        out: List[Dict[str, Any]] = []
        for cid, dist, meta, doc in zip(ids, dists, metas, docs):
            sim = max(0.0, min(1.0, 1.0 - float(dist)))
            out.append({"id": cid, "score": sim, "metadata": meta or {}, "document": doc or ""})
        return out

    def delete_by_document(self, document_id: str) -> None:
        try:
            self.collection.delete(where={"document_id": document_id})
        except Exception as exc:
            logger.debug("Chroma delete_by_document(%s): %s", document_id, exc)


class InMemoryVectorStore:
    """Lightweight deterministic fallback vector store for isolated unit tests."""

    def __init__(self) -> None:
        self._records: Dict[str, Dict[str, Any]] = {}

    def upsert(
        self,
        ids: List[str],
        embeddings: List[List[float]],
        documents: List[str],
        metadatas: List[Dict[str, Any]],
    ) -> None:
        for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas):
            self._records[cid] = {"id": cid, "embedding": emb, "document": doc, "metadata": meta}

    def query(
        self,
        query_embedding: List[float],
        *,
        top_k: int = 10,
        allowed_document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        allowed = set(allowed_document_ids) if allowed_document_ids is not None else None
        scored: List[Dict[str, Any]] = []
        for rec in self._records.values():
            doc_id = str(rec["metadata"].get("document_id", ""))
            if allowed is not None and doc_id not in allowed:
                continue
            sim = _cosine(query_embedding, rec["embedding"])
            scored.append({"id": rec["id"], "score": sim, "metadata": rec["metadata"], "document": rec["document"]})
        scored.sort(key=lambda r: r["score"], reverse=True)
        return scored[:top_k]

    def delete_by_document(self, document_id: str) -> None:
        doomed = [cid for cid, rec in self._records.items() if str(rec["metadata"].get("document_id", "")) == document_id]
        for cid in doomed:
            self._records.pop(cid, None)


def _cosine(a: List[float], b: List[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, sum(x * y for x, y in zip(a, b)) / (na * nb))
