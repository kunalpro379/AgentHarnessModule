"""Conversation memory: one record per conversation thread.

Keeps a rolling summary, detected topics and decisions/action items, so the agent can answer
"what did we discuss last month?" without replaying full transcripts. Full transcripts stay in
the conversation store; this is the searchable digest.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol

_DECISION = re.compile(
    r"\b(decided|agreed|will|going to|plan to|let'?s|action item|next step|follow up|todo|to-do|remind me)\b", re.I)
_WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9]{2,}")
_STOP = set("""this that with from have what when where which your about there their would could should
please thanks thank help need want also into just like make more than them they then were been being
does doing done here only some very will shall tell show give know the and for you are was did can how
why who our all any not but last time discuss discussed talk talked earlier previous remember week month
okay""".split())

MAX_SUMMARY_LINES = 12
MAX_DECISIONS = 20


class ConversationBackend(Protocol):
    def get_conversation(self, partner_id: str, conversation_id: str) -> Optional[Dict[str, Any]]: ...
    def upsert_conversation(self, row: Dict[str, Any]) -> None: ...
    def list_conversations(self, partner_id: str, limit: int = 100) -> List[Dict[str, Any]]: ...
    def delete_conversation(self, partner_id: str, conversation_id: str) -> bool: ...


def _topics(text: str, existing: List[str], k: int = 8) -> List[str]:
    counts: Dict[str, int] = {t: 3 for t in existing}
    for w in _WORD.findall(text.lower()):
        if w not in _STOP:
            counts[w] = counts.get(w, 0) + 1
    return [w for w, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:k]]


@dataclass
class ConversationMemory:
    backend: ConversationBackend

    def record_turn(self, owner: str, conversation_id: str, user_text: str, reply_text: str,
                    *, title: str = "", now: Optional[float] = None) -> Dict[str, Any]:
        t = now or time.time()
        row = self.backend.get_conversation(owner, conversation_id) or {
            "conversation_id": conversation_id, "partner_id": owner, "title": title or user_text[:80],
            "summary": "", "topics_json": "[]", "decisions_json": "[]", "turns": 0, "first_t": t, "last_t": t,
            "status": "active",
        }
        lines = [ln for ln in str(row.get("summary") or "").splitlines() if ln.strip()]
        lines.append(f"- Asked: {' '.join(user_text.split())[:160]}")
        lines = lines[-MAX_SUMMARY_LINES:]
        decisions = json.loads(row.get("decisions_json") or "[]")
        for sentence in re.split(r"(?<=[.!?])\s+", f"{user_text} {reply_text}"):
            s = " ".join(sentence.split())
            if 12 <= len(s) <= 240 and _DECISION.search(s) and s not in decisions:
                decisions.append(s)
        topics = _topics(user_text, json.loads(row.get("topics_json") or "[]"))
        row.update({
            "title": row.get("title") or title or user_text[:80],
            "summary": "\n".join(lines),
            "topics_json": json.dumps(topics),
            "decisions_json": json.dumps(decisions[-MAX_DECISIONS:]),
            "turns": int(row.get("turns") or 0) + 1,
            "last_t": t,
            "status": "active",
        })
        self.backend.upsert_conversation(row)
        return self._public(row)

    @staticmethod
    def _public(r: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "conversation_id": r["conversation_id"], "title": r.get("title") or "",
            "summary": r.get("summary") or "", "topics": json.loads(r.get("topics_json") or "[]"),
            "decisions": json.loads(r.get("decisions_json") or "[]"), "turns": int(r.get("turns") or 0),
            "first_t": float(r.get("first_t") or 0), "last_t": float(r.get("last_t") or 0),
        }

    def list(self, owner: str, limit: int = 100) -> List[Dict[str, Any]]:
        return [self._public(r) for r in self.backend.list_conversations(owner, limit)]

    def search(self, owner: str, query: str, k: int = 3, *, since: Optional[float] = None) -> List[Dict[str, Any]]:
        terms = {w for w in _WORD.findall((query or "").lower()) if w not in _STOP}
        scored = []
        for c in self.list(owner, 200):
            if since and c["last_t"] < since:
                continue
            hay = f"{c['title']} {c['summary']} {' '.join(c['topics'])} {' '.join(c['decisions'])}".lower()
            score = sum(1 for w in terms if w in hay)
            if score or not terms:
                scored.append((score, c["last_t"], c))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [c for _, _, c in scored[:k]]

    def forget(self, owner: str, conversation_id: str) -> bool:
        return self.backend.delete_conversation(owner, conversation_id)
