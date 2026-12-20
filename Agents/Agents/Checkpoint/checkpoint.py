from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class CheckpointPosition:
    step: int = 0
    message_count: int = 0
    phase: str = "running"


@dataclass
class Checkpoint:
    run_id: str
    position: CheckpointPosition
    messages: list[dict[str, Any]] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "position": {"step": self.position.step,
                         "message_count": self.position.message_count,
                         "phase": self.position.phase},
            "messages": self.messages,
            "state": self.state,
            "ts": self.ts,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Checkpoint":
        pos = data.get("position") or {}
        return cls(
            run_id=data.get("run_id", ""),
            position=CheckpointPosition(
                step=int(pos.get("step", 0)),
                message_count=int(pos.get("message_count", 0)),
                phase=str(pos.get("phase", "running")),
            ),
            messages=list(data.get("messages") or []),
            state=dict(data.get("state") or {}),
            ts=float(data.get("ts", time.time())),
        )


class CheckpointManager:
    """Append-only JSONL checkpoint store for resumable agent runs."""

    def __init__(self, workspace: str | Path):
        self.dir = Path(workspace) / ".agent_checkpoints"
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, run_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in run_id)
        return self.dir / f"{safe}.jsonl"

    def save(self, checkpoint: Checkpoint) -> Path:
        path = self._path(checkpoint.run_id)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(checkpoint.to_dict(), ensure_ascii=False,
                                default=str) + "\n")
        return path

    def latest(self, run_id: str) -> Checkpoint | None:
        path = self._path(run_id)
        if not path.exists():
            return None
        last: dict[str, Any] | None = None
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                last = json.loads(line)
            except json.JSONDecodeError:
                continue
        return Checkpoint.from_dict(last) if last else None

    def list_runs(self) -> list[str]:
        return sorted(p.stem for p in self.dir.glob("*.jsonl"))

    def new_run_id(self, prefix: str = "run") -> str:
        return f"{prefix}_{uuid.uuid4().hex[:12]}"
