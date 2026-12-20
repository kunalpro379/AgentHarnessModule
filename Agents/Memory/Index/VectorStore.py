"""Persistent local vector store backed by ChromaDB.

Stores memory item embeddings on disk so restarts never re-embed.
Collection name embeds the vector dimension so switching embedders
creates a fresh collection instead of corrupting the old one.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator, Optional


_CLIENTS: dict[str, Any] = {}
_REFS: dict[str, int] = {}


class PersistentVectorStore:
    """Thin wrapper over chromadb.PersistentClient for memory vectors."""

    def __init__(self, path: str | Path, namespace: str = "memory",
                 dim: int = 0, agent_id: str = "base") -> None:
        import chromadb

        self.path = Path(path).resolve()
        self.path.mkdir(parents=True, exist_ok=True)
        self.agent_id = agent_id
        self.dim = dim
        self._closed = False
        key = str(self.path)
        client = _CLIENTS.get(key)
        if client is None:
            client = chromadb.PersistentClient(path=key)
            _CLIENTS[key] = client
            _REFS[key] = 0
        _REFS[key] += 1
        self._client = client
        self._collection = self._client.get_or_create_collection(
            name=f"{namespace}_d{dim or 'x'}",
            metadata={"hnsw:space": "cosine"},
        )

    def upsert(self, id_: str, vector: list[float], payload: Optional[dict] = None,
               slot: int = -1, size: int = 0, session_id: str = "") -> None:
        meta: dict[str, Any] = {
            "agent_id": self.agent_id,
            "session_id": session_id,
            "slot": int(slot),
            "size": int(size),
        }
        if payload is not None:
            meta["payload"] = json.dumps(payload, default=str)
        self._collection.upsert(
            ids=[id_],
            embeddings=[vector],
            metadatas=[meta],
        )

    def delete(self, id_: str) -> None:
        try:
            self._collection.delete(ids=[id_])
        except Exception:
            pass

    def get_all(self) -> list[tuple[str, list[float], dict[str, Any]]]:
        data = self._collection.get(
            include=["embeddings", "metadatas"],
        )
        ids = data.get("ids")
        embs = data.get("embeddings")
        metas = data.get("metadatas")
        ids = list(ids) if ids is not None else []
        embs = list(embs) if embs is not None else []
        metas = list(metas) if metas is not None else []
        out: list[tuple[str, list[float], dict[str, Any]]] = []
        for i, id_ in enumerate(ids):
            vec = embs[i] if i < len(embs) else None
            meta = metas[i] if i < len(metas) else {}
            if vec is None or meta is None:
                continue
            out.append((str(id_), [float(x) for x in vec], dict(meta)))
        return out

    def count(self) -> int:
        try:
            return int(self._collection.count())
        except Exception:
            return 0

    def iter_all(self) -> Iterator[tuple[str, list[float], dict[str, Any]]]:
        yield from self.get_all()

    def close(self) -> None:
        """Release this store's reference; closes the client when last."""
        if self._closed:
            return
        self._closed = True
        key = str(self.path)
        _REFS[key] = _REFS.get(key, 1) - 1
        if _REFS.get(key, 0) <= 0:
            client = _CLIENTS.pop(key, None)
            _REFS.pop(key, None)
            if client is not None:
                try:
                    client.close()
                except Exception:
                    try:
                        client._system.stop()
                    except Exception:
                        pass

    @classmethod
    def close_all(cls) -> None:
        """Close every cached client (shutdown / test teardown)."""
        for client in list(_CLIENTS.values()):
            try:
                client.close()
            except Exception:
                try:
                    client._system.stop()
                except Exception:
                    pass
        _CLIENTS.clear()
        _REFS.clear()
