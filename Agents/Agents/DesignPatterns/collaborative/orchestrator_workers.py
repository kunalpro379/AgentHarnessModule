from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider

WorkerFn = Callable[[str, dict[str, Any]], Any]


class OrchestratorWorkers:
    """C4 Orchestrator-Workers — supervisor decomposes, delegates, synthesizes."""

    name = "orchestrator_workers"

    DECOMP_SYSTEM = (
        "You are the orchestrator. Decompose the objective into {n} independent "
        "worker tasks. Each task must be self-contained (include all needed "
        "context). Respond with JSON: "
        "{{\"tasks\": [{{\"id\": 1, \"title\": \"...\", \"instructions\": \"...\"}}]}}."
    )

    SYNTH_SYSTEM = (
        "You are the orchestrator synthesizing worker results into the final "
        "deliverable for the original objective. Resolve contradictions, keep "
        "verified facts, and state remaining gaps explicitly."
    )

    def __init__(self, model: ModelProvider, workers: dict[str, WorkerFn] | None = None,
                 default_worker: WorkerFn | None = None, max_workers: int = 4):
        self.model = model
        self.workers = workers or {}
        self.default_worker = default_worker
        self.max_workers = bounded(max_workers, 1, 8, 4)

    def _dispatch(self, task: dict) -> Any:
        worker_name = str(task.get("worker") or "")
        instructions = str(task.get("instructions") or task.get("title") or "")
        fn = self.workers.get(worker_name) or self.default_worker
        if fn is None:
            return call_text(
                self.model,
                "Complete this delegated task independently and thoroughly.",
                instructions,
            )
        return fn(instructions, {"task": task})

    def run(self, objective: str, max_tasks: int = 4,
            **kwargs: Any) -> PatternResult:
        max_tasks = bounded(max_tasks, 1, 8, 4)
        steps: list[dict] = []
        try:
            data = call_json(
                self.model,
                self.DECOMP_SYSTEM.format(n=max_tasks),
                objective,
            )
        except Exception as exc:
            return PatternResult(success=False, error=f"decomposition failed: {exc}")

        tasks = data.get("tasks") if isinstance(data, dict) else data
        if not isinstance(tasks, list) or not tasks:
            return PatternResult(success=False, error="orchestrator produced no tasks")
        tasks = tasks[:max_tasks]

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(len(tasks), self.max_workers)) as pool:
            results = list(pool.map(self._safe_dispatch, tasks))

        worker_results = []
        for i, (task, res) in enumerate(zip(tasks, results), 1):
            ok = not (isinstance(res, dict) and res.get("error"))
            steps.append({"kind": "worker", "id": task.get("id", i),
                          "title": task.get("title", ""), "ok": ok, "ts": now_ms()})
            worker_results.append({"task": task, "result": res})

        payload = json.dumps(worker_results, ensure_ascii=False, default=str)[:14000]
        try:
            output = call_text(
                self.model, self.SYNTH_SYSTEM,
                f"OBJECTIVE: {objective}\nWORKER RESULTS:\n{payload}",
            )
        except Exception as exc:
            return PatternResult(success=False, error=str(exc), steps=steps)

        return PatternResult(success=True, output=output, steps=steps,
                             metadata={"tasks": tasks, "results": worker_results})

    def _safe_dispatch(self, task: dict) -> Any:
        try:
            return self._dispatch(task)
        except Exception as exc:
            return {"error": str(exc)}
