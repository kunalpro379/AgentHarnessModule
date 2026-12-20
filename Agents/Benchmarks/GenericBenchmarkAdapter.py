from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from Agents.Agents.AgentConfig import AgentConfig
from Agents.Agents.Harness import Harness
from Agents.LLM.Model import ModelProvider
from Agents.Storage.EventLog import EventLog

from .BenchmarkAdapter import BenchmarkAdapter, BenchmarkTask


class GenericBenchmarkAdapter(BenchmarkAdapter):
    def __init__(self, name: str, dataset_root: Path, workspace: Path,
                 solver_model: ModelProvider, judge_model: ModelProvider | None = None):
        if name not in {"jobbench", "workbuddy", "harveylab"}:
            raise ValueError("unsupported benchmark")
        self.name = name
        self.dataset_root = dataset_root.resolve()
        self.workspace = workspace.resolve()
        self.solver_model = solver_model
        self.judge_model = judge_model
        self._manifest_path = self.dataset_root / "manifest.json"

    def tasks(self, split: str = "all") -> list[BenchmarkTask]:
        if not self._manifest_path.is_file():
            raise FileNotFoundError(
                f"benchmark manifest not found: {self._manifest_path}\n"
                "create manifest.json with rows of "
                "{task_id, domain, instruction, source, split}")
        rows = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        return [
            BenchmarkTask(row["task_id"], row.get("domain", "general"), row["instruction"],
                          self.dataset_root / row.get("source", ""))
            for row in rows if split == "all" or row.get("split", "all") == split
        ]

    def execute(self, task: BenchmarkTask, harness_dir: Path | None, run_id: str) -> Path:
        from Agents.Paths import state_dir
        run_dir = state_dir(self.workspace) / "square" / "executions" / run_id.replace("/", "__")
        run_dir.mkdir(parents=True, exist_ok=True)
        config = AgentConfig(interactive=False, memory=False)
        harness = Harness(self.solver_model, self.workspace, config,
                          log=EventLog(run_dir / "events.jsonl"))
        result = harness.run(task.instruction)
        (run_dir / "trajectory.md").write_text(result.text, encoding="utf-8")
        (run_dir / "result.txt").write_text(result.text, encoding="utf-8")
        return run_dir

    def trajectory(self, run_dir: Path) -> str:
        path = run_dir / "trajectory.md"
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def deliverable(self, run_dir: Path) -> str:
        for name in ("deliverable.txt", "result.txt"):
            path = run_dir / name
            if path.is_file():
                return path.read_text(encoding="utf-8")
        return ""

    def score(self, run_dir: Path, task: BenchmarkTask) -> dict[str, Any] | None:
        rubric_path = (task.source_root or self.dataset_root) / "rubric.json"
        if not rubric_path.is_file() or self.judge_model is None:
            return None
        rubric = json.loads(rubric_path.read_text(encoding="utf-8"))
        response = self.judge_model.complete([{
            "role": "user",
            "content": "Return JSON containing a numeric score from 0 to 1.\n"
                       f"Rubric: {rubric}\nDeliverable:\n{self.deliverable(run_dir)}",
        }], [])
        try:
            payload = json.loads(response.text)
        except ValueError:
            return {"score": None, "raw": response.text}
        return payload if isinstance(payload, dict) else {"score": payload}
