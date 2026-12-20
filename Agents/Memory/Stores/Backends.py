"""Storage protocols for the multi-user memory engine, with in-memory defaults.

Rows are plain dicts. The owner column is called ``partner_id`` for compatibility with the
existing short-term/conversation protocols (``STMBackend`` / ``ConversationBackend``); it holds
whatever id the application uses for a user.

* ``LongTermBackend``  - bitemporal facts + indexed memory items (semantic/episodic/procedural)
* ``STMBackend`` / ``ConversationBackend`` - see Working/ShortTermMemory.py and
  Episodic/ConversationMemory.py; ``InMemoryTierBackend`` implements both.
"""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional, Protocol


class LongTermBackend(Protocol):
    def load_facts(self, partner_id: str) -> List[Dict[str, Any]]: ...
    def load_active_items(self, partner_id: str) -> List[Dict[str, Any]]: ...
    def upsert_fact(self, row: Dict[str, Any]) -> None: ...
    def upsert_item(self, row: Dict[str, Any]) -> None: ...
    def soft_delete_item(self, partner_id: str, item_id: str) -> bool: ...
    def soft_delete_fact(self, partner_id: str, fact_id: str) -> bool: ...


class InMemoryLongTermBackend:
    """Dict-backed ``LongTermBackend`` (default when no database is injected)."""

    def __init__(self) -> None:
        self._facts: Dict[str, Dict[str, Any]] = {}
        self._items: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.RLock()

    def load_facts(self, partner_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._facts.values() if r.get("partner_id") == partner_id]

    def load_active_items(self, partner_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._items.values()
                    if r.get("partner_id") == partner_id and r.get("status", "active") == "active"]

    def upsert_fact(self, row: Dict[str, Any]) -> None:
        with self._lock:
            self._facts[str(row["id"])] = dict(row)

    def upsert_item(self, row: Dict[str, Any]) -> None:
        with self._lock:
            self._items[str(row["id"])] = dict(row)

    def soft_delete_item(self, partner_id: str, item_id: str) -> bool:
        with self._lock:
            r = self._items.get(item_id)
            if not r or r.get("partner_id") != partner_id or r.get("status") == "deleted":
                return False
            r["status"] = "deleted"
            return True

    def soft_delete_fact(self, partner_id: str, fact_id: str) -> bool:
        with self._lock:
            r = self._facts.get(fact_id)
            if not r or r.get("partner_id") != partner_id or r.get("status") == "deleted":
                return False
            r["status"] = "deleted"
            return True


class InMemoryTierBackend:
    """Dict-backed short-term + conversation-digest backend."""

    def __init__(self) -> None:
        self._stm: Dict[str, Dict[str, Any]] = {}
        self._convs: Dict[tuple, Dict[str, Any]] = {}
        self._lock = threading.RLock()

    # ---- short-term
    def add_stm(self, row: Dict[str, Any]) -> None:
        with self._lock:
            self._stm[str(row["id"])] = dict(row)

    def load_stm(self, partner_id: str, now: float, conversation_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            rows = [dict(r) for r in self._stm.values()
                    if r["partner_id"] == partner_id and float(r["expires_at"]) > now
                    and (conversation_id is None or r["conversation_id"] == conversation_id)]
        return sorted(rows, key=lambda r: float(r["t"]))

    def purge_stm(self, now: float, partner_id: Optional[str] = None, item_id: Optional[str] = None) -> int:
        with self._lock:
            if partner_id and item_id:
                r = self._stm.get(item_id)
                if r and r["partner_id"] == partner_id:
                    del self._stm[item_id]
                    return 1
                return 0
            dead = [k for k, r in self._stm.items() if float(r["expires_at"]) <= now]
            for k in dead:
                del self._stm[k]
            return len(dead)

    def trim_stm(self, partner_id: str, conversation_id: str, keep: int) -> None:
        rows = self.load_stm(partner_id, 0.0, conversation_id)
        extra = rows[:-keep] if keep > 0 else rows
        with self._lock:
            for r in extra:
                self._stm.pop(r["id"], None)

    # ---- conversations
    def get_conversation(self, partner_id: str, conversation_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            r = self._convs.get((partner_id, conversation_id))
            return dict(r) if r else None

    def upsert_conversation(self, row: Dict[str, Any]) -> None:
        with self._lock:
            self._convs[(row["partner_id"], row["conversation_id"])] = dict(row)

    def list_conversations(self, partner_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            rows = [dict(r) for (pid, _), r in self._convs.items()
                    if pid == partner_id and r.get("status", "active") == "active"]
        rows.sort(key=lambda r: -float(r.get("last_t") or 0))
        return rows[:limit]

    def delete_conversation(self, partner_id: str, conversation_id: str) -> bool:
        with self._lock:
            return self._convs.pop((partner_id, conversation_id), None) is not None
