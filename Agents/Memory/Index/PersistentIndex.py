"""TensorIndex with ChromaDB write-through persistence.

Keeps the exact TensorIndex scoring semantics (full score matrix for
hybrid reranking) while persisting every vector to a local ChromaDB
collection. On startup, hydrate() rebuilds the in-memory matrix from
disk — no re-embedding needed.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import torch

from .TensorIndex import TensorIndex
from .VectorStore import PersistentVectorStore


class PersistentTensorIndex(TensorIndex):
    """TensorIndex backed by a PersistentVectorStore."""

    def __init__(self, dim: int, store: PersistentVectorStore,
                 agent_id: str = "base", session_id: str = "default") -> None:
        super().__init__(dim)
        self.store = store
        self.agent_id = agent_id
        self.session_id = session_id or "default"
        self.payloads: dict[str, dict[str, Any]] = {}
        self._persist_ok = True
        self._hydrated = False

    @classmethod
    def create(cls, dim: int, path: str | Path, namespace: str = "memory",
               agent_id: str = "base", session_id: str = "default"
               ) -> "PersistentTensorIndex | None":
        """Build a hydrated persistent index, or None if chroma unavailable."""
        try:
            store = PersistentVectorStore(path, namespace=namespace, dim=dim,
                                          agent_id=agent_id)
        except Exception:
            return None
        idx = cls(dim, store, agent_id=agent_id, session_id=session_id)
        idx.hydrate()
        return idx

    def _visible(self, meta: dict[str, Any], payload: dict[str, Any]) -> bool:
        """Agent + session visibility rules for hydrated records."""
        pmeta = payload.get("meta") or {}
        rec_agent = str((meta or {}).get("agent_id")
                        or pmeta.get("agent_id") or "base")
        if self.agent_id != "base" and rec_agent not in (self.agent_id, "shared"):
            return False
        if payload.get("scope") == "session":
            rec_session = str((meta or {}).get("session_id")
                              or pmeta.get("session_id") or "")
            if rec_session and rec_session != self.session_id:
                return False
        return True

    def add(self, ids: list[str], vectors: torch.Tensor,
            payloads: Optional[list[dict]] = None) -> None:
        super().add(ids, vectors)
        if not self._persist_ok:
            return
        for i, id_ in enumerate(ids):
            slot = self.slot_of.get(id_, -1)
            payload = payloads[i] if payloads and i < len(payloads) else None
            if payload is not None:
                self.payloads[id_] = payload
            try:
                self.store.upsert(
                    id_, vectors[i].tolist(), payload=payload,
                    slot=slot, size=self.size, session_id=self.session_id)
            except Exception:
                self._persist_ok = False
                return

    def remove(self, id_: str) -> None:
        super().remove(id_)
        self.payloads.pop(id_, None)
        if self._persist_ok:
            try:
                self.store.delete(id_)
            except Exception:
                self._persist_ok = False

    def refresh_payload(self, id_: str, payload: dict) -> None:
        """Re-upsert metadata payload for an existing id (vector unchanged)."""
        slot = self.slot_of.get(id_)
        if slot is None or not self._persist_ok:
            return
        try:
            self.store.upsert(id_, self.matrix[slot].tolist(), payload=payload,
                              slot=slot, size=self.size,
                              session_id=self.session_id)
            self.payloads[id_] = payload
        except Exception:
            self._persist_ok = False

    def hydrate(self) -> dict[str, dict[str, Any]]:
        """Rebuild matrix/slots from the store. Returns id -> item payload."""
        if self._hydrated:
            return dict(self.payloads)
        self._hydrated = True
        records = self.store.get_all()
        records.sort(key=lambda r: int((r[2] or {}).get("slot", 0)))
        max_slot = -1
        for id_, vec, meta in records:
            raw = (meta or {}).get("payload")
            payload: dict[str, Any] = {}
            if raw:
                try:
                    payload = json.loads(raw)
                except Exception:
                    payload = {}
            if not self._visible(meta or {}, payload):
                continue
            try:
                slot = int((meta or {}).get("slot", max_slot + 1))
            except Exception:
                slot = max_slot + 1
            slot = max(slot, 0)
            self._grow(slot + 1)
            self.matrix[slot] = torch.tensor(vec, dtype=self.matrix.dtype)
            self.alive[slot] = True
            self.slot_of[id_] = slot
            self.id_of[slot] = id_
            max_slot = max(max_slot, slot)
            if payload:
                self.payloads[id_] = payload
        self.size = max_slot + 1
        return dict(self.payloads)
