"""Short-term memory (STM): the last few turns of each conversation, with expiry.

STM is what the agent needs *right now*: recent turns and scratch notes for the active
conversation. It is bounded (``max_turns``) and expires (``ttl_s``). Anything worth keeping
is promoted to long-term memory by the writer/consolidation, not by STM itself.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol


class STMBackend(Protocol):
    def add_stm(self, row: Dict[str, Any]) -> None: ...
    def load_stm(self, partner_id: str, now: float, conversation_id: Optional[str] = None) -> List[Dict[str, Any]]: ...
    def purge_stm(self, now: float, partner_id: Optional[str] = None, item_id: Optional[str] = None) -> int: ...
    def trim_stm(self, partner_id: str, conversation_id: str, keep: int) -> None: ...


@dataclass
class ShortTermMemory:
    backend: STMBackend
    max_turns: int = 12
    ttl_s: float = 6 * 3600

    def add(self, owner: str, conversation_id: str, role: str, text: str, *, now: Optional[float] = None) -> str:
        t = now or time.time()
        item_id = f"stm_{uuid.uuid4().hex[:12]}"
        self.backend.add_stm({
            "id": item_id, "partner_id": owner, "conversation_id": conversation_id,
            "role": role[:16], "text": text[:4000], "t": t, "expires_at": t + self.ttl_s,
        })
        self.backend.trim_stm(owner, conversation_id, self.max_turns)
        return item_id

    def recent(self, owner: str, conversation_id: Optional[str] = None, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
        rows = self.backend.load_stm(owner, now or time.time(), conversation_id)
        return [{"id": r["id"], "conversation_id": r["conversation_id"], "role": r["role"], "text": r["text"],
                 "t": float(r["t"]), "expires_at": float(r["expires_at"])} for r in rows]

    def render(self, owner: str, conversation_id: str) -> str:
        return "\n".join(f"{r['role']}: {r['text'][:400]}" for r in self.recent(owner, conversation_id))

    def forget(self, owner: str, item_id: str) -> bool:
        return self.backend.purge_stm(0.0, partner_id=owner, item_id=item_id) > 0

    def expire(self) -> int:
        return self.backend.purge_stm(time.time())
