from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class StageResult:
    label: str
    dimension: str
    notes: str = ""
    error: str = ""
    fallback: bool = False
    tree: dict[str, str] = field(default_factory=dict)


@dataclass
class ModeResult:
    mode: str
    task_id: str
    stages: list[StageResult] = field(default_factory=list)
    finals: list[str] = field(default_factory=list)
    rollouts: dict[str, Path] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "task_id": self.task_id,
            "stages": [stage.__dict__ for stage in self.stages],
            "finals": self.finals,
            "rollouts": {key: str(value) for key, value in self.rollouts.items()},
        }

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
