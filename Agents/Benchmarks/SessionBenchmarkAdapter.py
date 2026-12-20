from __future__ import annotations

from pathlib import Path

from Agents.LLM.Model import ModelProvider
from Agents.Memory.RunMemory import RunMemory

from .BenchmarkAdapter import BenchmarkAdapter, BenchmarkTask


class SessionBenchmarkAdapter(BenchmarkAdapter):
    """Benchmark built from the agent's own run history.

    Every recorded task in .agents/.harness/learnings/runs.jsonl becomes a benchmark
    task, so Harness Square adapts from real usage instead of static datasets.
    """

    name = "session"

    def __init__(self, runs_path: str | Path, workspace: Path,
                 solver_model: ModelProvider, judge_model: ModelProvider | None = None,
                 limit: int = 50):
        self.runs_path = Path(runs_path)
        self.workspace = Path(workspace).resolve()
        self.solver_model = solver_model
        self.judge_model = judge_model
        self.limit = limit

    def tasks(self, split: str = "all") -> list[BenchmarkTask]:
        entries = RunMemory(self.runs_path, max_runs=10_000).all()
        recent = entries[-self.limit:]
        tasks: list[BenchmarkTask] = []
        for index, entry in enumerate(recent):
            instruction = str(entry.get("task", "")).strip()
            if len(instruction) < 8:
                continue
            status = entry.get("status", "")
            tasks.append(BenchmarkTask(
                task_id=f"run-{len(entries) - len(recent) + index}",
                domain=f"session/{status or 'unknown'}",
                instruction=instruction,
                source_root=self.runs_path.parent))
        tasks.reverse()
        return tasks

    def execute(self, task: BenchmarkTask, harness_dir: Path | None, run_id: str) -> Path:
        raise NotImplementedError("session rollouts run through RolloutExecutor")

    def trajectory(self, run_dir: Path) -> str:
        path = run_dir / "trajectory.md"
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def deliverable(self, run_dir: Path) -> str:
        for name in ("deliverable.txt", "result.txt"):
            path = run_dir / name
            if path.is_file():
                return path.read_text(encoding="utf-8")
        return ""

    def score(self, run_dir: Path, task: BenchmarkTask) -> dict | None:
        return None
