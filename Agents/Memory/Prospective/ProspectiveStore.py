"""Prospective memory store: custom reminders, scheduled intents, and follow-up triggers."""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from Agents.Memory.Stores.UserFiles import UserDocumentStore


@dataclass
class ProspectiveIntent:
    id: str
    intent: str
    due_label: str = ""
    trigger_at: Optional[float] = None
    priority: str = "normal"  # low | normal | high
    entity_ref: str = ""
    status: str = "pending"  # pending | completed | dismissed
    source: str = "user"  # user | agent | hitl
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ProspectiveStore:
    """Per-user prospective memory (reminders & future intent records)."""

    FILENAME = "prospective.json"

    def __init__(self, docs: UserDocumentStore) -> None:
        self.docs = docs
        self._lock = threading.Lock()

    def _load_rows(self, user_id: str) -> List[Dict[str, Any]]:
        data = self.docs.read_json(user_id, self.FILENAME, default=[])
        return data if isinstance(data, list) else []

    def _save_rows(self, user_id: str, rows: List[Dict[str, Any]]) -> None:
        self.docs.write_json(user_id, self.FILENAME, rows[-200:])

    def list_all(self, user_id: str, *, status: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._load_rows(user_id)
        if status:
            rows = [r for r in rows if str(r.get("status") or "pending") == status]
        return sorted(rows, key=lambda r: float(r.get("created_at") or 0), reverse=True)

    def list_pending(self, user_id: str, *, limit: int = 20) -> List[Dict[str, Any]]:
        return self.list_all(user_id, status="pending")[:limit]

    def add(
        self,
        user_id: str,
        intent: str,
        *,
        due_label: str = "",
        trigger_at: Optional[float] = None,
        priority: str = "normal",
        entity_ref: str = "",
        source: str = "user",
    ) -> Dict[str, Any]:
        clean = (intent or "").strip()
        if not clean:
            raise ValueError("intent cannot be empty")
        prio = priority if priority in ("low", "normal", "high") else "normal"
        rec = ProspectiveIntent(
            id=f"prosp_{uuid.uuid4().hex[:10]}",
            intent=clean,
            due_label=(due_label or "").strip(),
            trigger_at=trigger_at,
            priority=prio,
            entity_ref=(entity_ref or "").strip(),
            source=(source or "user").strip(),
        ).to_dict()
        with self._lock:
            rows = self._load_rows(user_id)
            rows.append(rec)
            self._save_rows(user_id, rows)
        return rec

    def update_status(self, user_id: str, intent_id: str, status: str) -> Optional[Dict[str, Any]]:
        if status not in ("pending", "completed", "dismissed"):
            raise ValueError(f"Unsupported prospective status: {status}")
        with self._lock:
            rows = self._load_rows(user_id)
            for row in rows:
                if str(row.get("id")) == intent_id:
                    row["status"] = status
                    row["updated_at"] = time.time()
                    self._save_rows(user_id, rows)
                    return dict(row)
        return None

    def delete(self, user_id: str, intent_id: str) -> bool:
        with self._lock:
            rows = self._load_rows(user_id)
            kept = [r for r in rows if str(r.get("id")) != intent_id]
            if len(kept) == len(rows):
                return False
            self._save_rows(user_id, kept)
            return True
