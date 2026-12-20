from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Session:
    id: str
    workspace: str
    created: float
    task: str = ""
    status: str = "open"
    meta: dict[str, Any] = field(default_factory=dict)


class SessionStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def create(self, workspace: str | Path, task: str = "") -> Session:
        s = Session(id=uuid.uuid4().hex[:12], workspace=str(workspace),
                    created=time.time(), task=task)
        self._write(s)
        return s

    def _path(self, sid: str) -> Path:
        return self.root / f"{sid}.json"

    def _write(self, s: Session) -> None:
        self._path(s.id).write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")

    def get(self, sid: str) -> Session | None:
        p = self._path(sid)
        if not p.exists():
            return None
        return Session(**json.loads(p.read_text(encoding="utf-8")))

    def list(self) -> list[Session]:
        out = []
        for p in sorted(self.root.glob("*.json")):
            try:
                out.append(Session(**json.loads(p.read_text(encoding="utf-8"))))
            except (json.JSONDecodeError, TypeError):
                continue
        return out

    def close(self, sid: str, status: str = "closed") -> None:
        s = self.get(sid)
        if s:
            s.status = status
            self._write(s)
