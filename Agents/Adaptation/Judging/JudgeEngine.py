from __future__ import annotations

from pathlib import Path

from Agents.Benchmarks.BenchmarkAdapter import BenchmarkTask


class JudgeEngine:
    def judge(self, adapter, task: BenchmarkTask, run_dir: Path) -> dict | None:
        return adapter.score(run_dir, task)
