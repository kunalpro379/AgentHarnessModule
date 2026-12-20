"""Persistent session thread and conversation history store."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


class ThreadStore:
    """Manages persistent session threads and conversation messages on disk."""

    def __init__(self, state_dir: Path):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_file = self.state_dir / "sessions.json"
        self.active_session_id: str = "default_session"
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.history: Dict[str, List[Dict[str, Any]]] = {}
        self._load()

    def _load(self) -> None:
        if not self.sessions_file.exists():
            return
        try:
            data = json.loads(self.sessions_file.read_text(encoding="utf-8"))
            self.active_session_id = data.get("active_session_id", "default_session")
            self.sessions = data.get("sessions", {})
            self.history = data.get("history", {})
        except Exception:
            pass

    def _save(self) -> None:
        try:
            payload = {
                "active_session_id": self.active_session_id,
                "sessions": self.sessions,
                "history": self.history,
            }
            self.sessions_file.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        except Exception:
            pass

    def ensure_session(self, session_id: Optional[str] = None, title: Optional[str] = None, model: Optional[str] = None) -> str:
        sid = session_id or self.active_session_id or "default_session"
        now = time.time()
        if sid not in self.sessions:
            self.sessions[sid] = {
                "created_at": now,
                "last_active": now,
                "title": title or "New Hyperflow Task",
                "model": model or "",
                "message_count": len(self.history.get(sid, [])),
            }
        else:
            self.sessions[sid]["last_active"] = now
            if title:
                self.sessions[sid]["title"] = title
            if model:
                self.sessions[sid]["model"] = model
        self.active_session_id = sid
        self._save()
        return sid

    def append_message(self, session_id: str, role: str, content: str, extra: Optional[Dict[str, Any]] = None) -> None:
        self.ensure_session(session_id)
        msg: Dict[str, Any] = {"role": role, "content": content, "timestamp": time.time()}
        if extra:
            msg.update(extra)
        self.history.setdefault(session_id, []).append(msg)
        self.sessions[session_id]["message_count"] = len(self.history[session_id])
        self.sessions[session_id]["last_active"] = time.time()
        self._save()

    def set_history(self, session_id: str, messages: List[Dict[str, Any]], title: Optional[str] = None) -> None:
        self.ensure_session(session_id, title=title)
        self.history[session_id] = list(messages)
        self.sessions[session_id]["message_count"] = len(messages)
        self.sessions[session_id]["last_active"] = time.time()
        self._save()

    def get_history(self, session_id: str) -> List[Dict[str, Any]]:
        return list(self.history.get(session_id, []))

    def delete_session(self, session_id: str) -> str:
        self.sessions.pop(session_id, None)
        self.history.pop(session_id, None)
        if self.active_session_id == session_id:
            self.active_session_id = next(iter(self.sessions.keys()), "default_session")
        self._save()
        return self.active_session_id
