"""Human-in-the-loop Q&A memory: every clarification question the agent asked and the answer.

Records (default file ``hitl_history.json``, newest 300 kept)::

    {"id", "conversation_id", "kind", "mode", "question", "options", "answer", "preference_key", "ts"}
"""
from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Sequence

from Agents.Memory.Stores.UserFiles import UserDocumentStore


class HitlStore:
    def __init__(self, docs: UserDocumentStore, *, filename: str = "hitl_history.json", max_items: int = 300) -> None:
        self.docs = docs
        self.filename = filename
        self.max_items = max_items
        self._lock = threading.RLock()

    def list(self, owner: str, conversation_id: Optional[str] = None) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = self.docs.read_json(owner, self.filename, [])
        if conversation_id:
            rows = [r for r in rows if r.get("conversation_id") == conversation_id]
        return sorted(rows, key=lambda r: -float(r.get("ts") or 0.0))

    def record(self, owner: str, *, interaction_id: str, question: str, answer: str, conversation_id: str = "",
               kind: str = "question", mode: str = "input", options: Sequence[str] = (),
               preference_key: str = "") -> Dict[str, Any]:
        entry = {"id": interaction_id or f"hitl_{uuid.uuid4().hex[:10]}", "conversation_id": conversation_id,
                 "kind": kind, "mode": mode, "question": question, "options": list(options or []),
                 "answer": str(answer), "preference_key": preference_key, "ts": time.time()}
        with self._lock:
            rows: List[Dict[str, Any]] = self.docs.read_json(owner, self.filename, [])
            rows = [r for r in rows if r.get("id") != entry["id"]]
            rows.append(entry)
            self.docs.write_json(owner, self.filename, rows[-self.max_items:])
        return entry
