"""Multi-user document vector index for memory tiers (one Chroma collection, owner-filtered).

Every record is ``(owner, tier, doc_id, text, metadata)``. Records are stored in a single
Chroma collection (ids ``<owner>::<tier>::<doc_id>``, metadata ``{owner_key, tier, importance,
confidence, t, ...}``) and mirrored into a small per-user JSON file so search still works
when Chroma is unavailable or the embedding dimension changed.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from Agents.Memory.Stores.UserFiles import UserDocumentStore, safe_id

logger = logging.getLogger(__name__)

_CLIENTS: Dict[str, Any] = {}
_CLIENTS_LOCK = threading.Lock()


def _chroma_client(path: Path) -> Any:
    import chromadb
    from chromadb.config import Settings

    key = str(path)
    with _CLIENTS_LOCK:
        client = _CLIENTS.get(key)
        if client is None:
            client = chromadb.PersistentClient(path=key, settings=Settings(anonymized_telemetry=False))
            _CLIENTS[key] = client
        return client


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na > 1e-9 and nb > 1e-9 else 0.0


class DocumentVectorIndex:
    def __init__(
        self,
        docs: UserDocumentStore,
        *,
        embedder: Any = None,
        chroma_dir: Optional[str | Path] = None,
        collection_name: str = "user_memory",
        owner_key: str = "partner_id",
        mirror_filename: str = "vectors_index.json",
        mirror_limit: int = 1500,
    ) -> None:
        self.docs = docs
        self.embedder = embedder
        self.owner_key = owner_key
        self.mirror_filename = mirror_filename
        self.mirror_limit = mirror_limit
        self.collection_name = collection_name
        self.chroma_dir = Path(chroma_dir).resolve() if chroma_dir else None
        self._lock = threading.RLock()
        self._collection = None
        if self.chroma_dir is not None:
            try:
                self.chroma_dir.mkdir(parents=True, exist_ok=True)
                self._collection = _chroma_client(self.chroma_dir).get_or_create_collection(
                    name=collection_name, metadata={"hnsw:space": "cosine"})
            except Exception as exc:
                logger.warning("Chroma memory collection unavailable, using local vector fallback: %s", exc)
                self._collection = None

    # ------------------------------------------------------------------ embedding
    def set_embedder(self, embedder: Any) -> None:
        self.embedder = embedder

    def embed(self, texts: List[str]) -> List[List[float]]:
        if self.embedder is not None:
            if hasattr(self.embedder, "embed_batch"):
                return [list(map(float, v)) for v in self.embedder.embed_batch(texts)]
            if hasattr(self.embedder, "encode"):
                return [list(map(float, v)) for v in self.embedder.encode(texts)]
        out: List[List[float]] = []
        for t in texts:  # stable token-hash fallback (128 dims)
            vec = [0.0] * 128
            for tok in re.findall(r"[a-z0-9_]{2,}", (t or "").lower()):
                vec[int(hashlib.md5(tok.encode()).hexdigest()[:8], 16) % 128] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out

    def full_id(self, owner: str, tier: str, doc_id: str) -> str:
        return f"{safe_id(owner)}::{tier}::{doc_id}"

    # ------------------------------------------------------------------ writes
    def upsert(self, owner: str, doc_id: str, tier: str, text: str, *, importance: float = 0.6,
               confidence: float = 0.85, t: Optional[float] = None,
               metadata: Optional[Dict[str, Any]] = None) -> None:
        clean = " ".join((text or "").split())
        if not clean:
            return
        now = float(t or time.time())
        meta: Dict[str, Any] = {self.owner_key: str(owner), "tier": str(tier), "importance": float(importance),
                                "confidence": float(confidence), "t": now}
        for k, v in (metadata or {}).items():
            if isinstance(v, (str, int, float, bool)):
                meta[str(k)] = v
            elif v is not None:
                meta[str(k)] = json.dumps(v, default=str)[:400]
        vec = self.embed([clean])[0]
        fid = self.full_id(owner, tier, doc_id)
        with self._lock:
            if self._collection is not None:
                try:
                    self._collection.upsert(ids=[fid], embeddings=[vec], documents=[clean[:4000]], metadatas=[meta])
                except Exception as exc:
                    logger.debug("Chroma memory upsert skipped (%s); JSON mirror still updated", exc)
            records: Dict[str, Any] = self.docs.read_json(owner, self.mirror_filename, {})
            records[fid] = {"id": fid, "raw_id": doc_id, "tier": tier, "text": clean[:4000], "embedding": vec,
                            "importance": float(importance), "confidence": float(confidence), "t": now, "meta": meta}
            if len(records) > self.mirror_limit:
                oldest = sorted(records.items(), key=lambda kv: float(kv[1].get("t", 0.0)))
                for k, _ in oldest[: len(records) - self.mirror_limit]:
                    records.pop(k, None)
            self.docs.write_json(owner, self.mirror_filename, records)

    def delete(self, owner: str, doc_id: str, tier: Optional[str] = None) -> None:
        with self._lock:
            records: Dict[str, Any] = self.docs.read_json(owner, self.mirror_filename, {})
            keys = [k for k, v in records.items()
                    if v.get("raw_id") == doc_id and (tier is None or v.get("tier") == tier)]
            if tier is not None:
                keys = list({*keys, self.full_id(owner, tier, doc_id)})
            for k in keys:
                records.pop(k, None)
            if keys:
                self.docs.write_json(owner, self.mirror_filename, records)
                if self._collection is not None:
                    try:
                        self._collection.delete(ids=keys)
                    except Exception:
                        pass

    # ------------------------------------------------------------------ search
    def search(self, owner: str, query: str, *, tiers: Optional[Sequence[str]] = None,
               k: int = 6) -> List[Dict[str, Any]]:
        q = " ".join((query or "").split())
        if not q:
            return []
        q_vec = self.embed([q])[0]
        want = set(tiers) if tiers else None

        def _rank(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            return sorted(rows, key=lambda x: -(0.7 * x["score"] + 0.3 * x["importance"]))[:k]

        with self._lock:
            if self._collection is not None:
                try:
                    where: Dict[str, Any] = {self.owner_key: str(owner)}
                    if tiers and len(tiers) == 1:
                        where = {"$and": [{self.owner_key: str(owner)}, {"tier": str(tiers[0])}]}
                    res = self._collection.query(query_embeddings=[q_vec], n_results=max(1, min(int(k) * 3, 30)),
                                                 where=where, include=["documents", "metadatas", "distances"])
                    out: List[Dict[str, Any]] = []
                    for mid, doc, meta, dist in zip((res.get("ids") or [[]])[0], (res.get("documents") or [[]])[0],
                                                    (res.get("metadatas") or [[]])[0],
                                                    (res.get("distances") or [[]])[0]):
                        m = meta or {}
                        tier = str(m.get("tier") or "semantic")
                        if want and tier not in want:
                            continue
                        out.append({"id": mid, "kind": tier, "tier": tier, "text": str(doc),
                                    "score": round(max(0.0, 1.0 - float(dist)), 4),
                                    "importance": float(m.get("importance") or 0.5),
                                    "recency": float(m.get("t") or 0.0), "meta": m})
                    if out:
                        return _rank(out)
                except Exception as exc:
                    logger.debug("Chroma vector query failed (%s), using JSON vector fallback", exc)
            records: Dict[str, Any] = self.docs.read_json(owner, self.mirror_filename, {})
        scored: List[Dict[str, Any]] = []
        for mid, rec in records.items():
            if want and rec.get("tier") not in want:
                continue
            tier = str(rec.get("tier") or "semantic")
            scored.append({"id": mid, "kind": tier, "tier": tier, "text": str(rec.get("text") or ""),
                           "score": round(cosine(q_vec, rec.get("embedding") or []), 4),
                           "importance": float(rec.get("importance") or 0.5),
                           "recency": float(rec.get("t") or 0.0), "meta": rec.get("meta") or {}})
        return _rank(scored)
