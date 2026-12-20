from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BenchmarkTask:
    task_id: str
    domain: str
    instruction: str
    source_root: Path | None = None


class BenchmarkAdapter:
    name = "benchmark"

    def tasks(self, split: str = "all") -> list[BenchmarkTask]:
        raise NotImplementedError

    def task(self, task_id: str) -> BenchmarkTask:
        for item in self.tasks():
            if item.task_id == task_id:
                return item
        raise KeyError(task_id)

    def execute(self, task: BenchmarkTask, harness_dir: Path | None, run_id: str) -> Path:
        raise NotImplementedError

    def trajectory(self, run_dir: Path) -> str:
        raise NotImplementedError

    def deliverable(self, run_dir: Path) -> str:
        raise NotImplementedError

    def delivered(self, run_dir: Path) -> bool:
        return bool(self.deliverable(run_dir).strip())

    def score(self, run_dir: Path, task: BenchmarkTask) -> dict | None:
        raise NotImplementedError
