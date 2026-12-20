from __future__ import annotations

import json
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class SessionManager(ABC):
    session_id: str

    @abstractmethod
    def initialize(self, agent: Any) -> None: ...

    @abstractmethod
    def append_message(self, message: Any, agent: Any = None) -> None: ...

    @abstractmethod
    def sync_agent(self, agent: Any) -> None: ...

    def close(self, agent: Any = None) -> None:
        pass


def _message_dict(message: Any) -> dict[str, Any]:
    if hasattr(message, "to_dict"):
        try:
            return message.to_dict()
        except Exception:
            pass
    if isinstance(message, dict):
        return dict(message)
    return {"role": getattr(message, "role", "user"),
            "content": getattr(message, "content", str(message))}


class InMemorySessionManager(SessionManager):
    def __init__(self, session_id: str | None = None) -> None:
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.messages: list[dict[str, Any]] = []
        self.agent_state: dict[str, Any] = {}
        self.created = time.time()

    def initialize(self, agent: Any) -> None:
        pass

    def append_message(self, message: Any, agent: Any = None) -> None:
        self.messages.append(_message_dict(message))

    def sync_agent(self, agent: Any) -> None:
        state = getattr(agent, "state", None)
        if state is not None:
            self.agent_state = {"task": getattr(state, "task", ""),
                                "step": getattr(state, "step", 0)}

    def list_messages(self) -> list[dict[str, Any]]:
        return list(self.messages)


class FileSessionManager(SessionManager):
    """Directory-per-session layout:

    <root>/<session_id>/
        session.json
        agents/<agent_id>/agent.json
        messages/<message_id>.json
    """

    def __init__(self, session_id: str, root: str | Path) -> None:
        self.session_id = session_id
        self.root = Path(root) / session_id
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "messages").mkdir(exist_ok=True)
        (self.root / "agents").mkdir(exist_ok=True)
        self._write_session()

    def _session_path(self) -> Path:
        return self.root / "session.json"

    def _write_session(self) -> None:
        data = {"session_id": self.session_id, "created": time.time(),
                "updated": time.time()}
        try:
            existing = json.loads(self._session_path().read_text(encoding="utf-8"))
            data["created"] = existing.get("created", data["created"])
        except Exception:
            pass
        self._session_path().write_text(json.dumps(data, indent=2),
                                        encoding="utf-8")

    def _agent_dir(self, agent: Any) -> Path:
        aid = str(getattr(agent, "subagent_id", "")
                  or getattr(getattr(agent, "config", None), "subagent_id", "")
                  or "main")
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in aid)
        d = self.root / "agents" / safe
        (d / "messages").mkdir(parents=True, exist_ok=True)
        return d

    def initialize(self, agent: Any) -> None:
        adir = self._agent_dir(agent)
        (adir / "agent.json").write_text(json.dumps({
            "agent_id": adir.name, "initialized": time.time(),
            "task": getattr(getattr(agent, "state", None), "task", ""),
        }, indent=2), encoding="utf-8")

    def append_message(self, message: Any, agent: Any = None) -> None:
        mid = uuid.uuid4().hex[:12]
        adir = self._agent_dir(agent) if agent is not None else self.root
        msg = _message_dict(message)
        msg["id"] = mid
        msg["ts"] = time.time()
        (adir / "messages" / f"{mid}.json").write_text(
            json.dumps(msg, ensure_ascii=False, default=str),
            encoding="utf-8")
        self._write_session()

    def sync_agent(self, agent: Any) -> None:
        adir = self._agent_dir(agent)
        state = getattr(agent, "state", None)
        (adir / "agent.json").write_text(json.dumps({
            "agent_id": adir.name, "synced": time.time(),
            "task": getattr(state, "task", "") if state else "",
            "step": getattr(state, "step", 0) if state else 0,
        }, indent=2), encoding="utf-8")

    def list_messages(self, agent: Any = None) -> list[dict[str, Any]]:
        base = (self._agent_dir(agent) if agent is not None else self.root)
        out = []
        for p in sorted((base / "messages").glob("*.json")):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                continue
        return out
