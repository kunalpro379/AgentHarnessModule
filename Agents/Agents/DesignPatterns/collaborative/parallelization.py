from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, WorkerFn, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider


class ParallelRunner:
    """C3 Parallelization — sectioning (fan-out sub-tasks) and voting (N samples)."""

    name = "parallelization"

    SECTION_SYSTEM = (
        "Split the task into {n} independent sub-tasks that can be answered "
        "separately. Respond with JSON: {{\"subtasks\": [\"...\"]}}."
    )

    JUDGE_SYSTEM = (
        "You are the aggregator. Combine these candidate answers into the "
        "single best response: keep correct facts, drop contradictions, "
        "prefer majority-supported claims. Output the final answer only."
    )

    def __init__(self, model: ModelProvider, max_workers: int = 4):
        self.model = model
        self.max_workers = bounded(max_workers, 1, 8, 4)

    def sectioning(self, task: str, n: int = 3,
                   worker: WorkerFn | None = None) -> PatternResult:
        n = bounded(n, 2, 8, 3)
        steps: list[dict] = []
        try:
            data = call_json(self.model, self.SECTION_SYSTEM.format(n=n), task)
        except Exception as exc:
            return PatternResult(success=False, error=f"sectioning failed: {exc}")
        subtasks = data.get("subtasks") if isinstance(data, dict) else data
        if not isinstance(subtasks, list) or not subtasks:
            return PatternResult(success=False, error="no subtasks produced")
        subtasks = [str(s) for s in subtasks[:n]]

        def _do(q: str) -> Any:
            if worker is not None:
                return worker(q)
            return call_text(self.model,
                             "Answer this sub-task precisely and completely.", q)

        with ThreadPoolExecutor(max_workers=min(len(subtasks), self.max_workers)) as pool:
            answers = list(pool.map(_do, subtasks))

        for i, (q, a) in enumerate(zip(subtasks, answers), 1):
            steps.append({"kind": "section", "part": i, "question": q,
                          "ok": True, "ts": now_ms()})

        combined = json.dumps(
            [{"subtask": q, "answer": a} for q, a in zip(subtasks, answers)],
            ensure_ascii=False, default=str)[:12000]
        try:
            output = call_text(
                self.model, self.JUDGE_SYSTEM,
                f"ORIGINAL TASK: {task}\nSUB-ANSWERS:\n{combined}",
            )
        except Exception as exc:
            return PatternResult(success=False, error=str(exc), steps=steps)
        return PatternResult(success=True, output=output, steps=steps,
                             metadata={"subtasks": subtasks})

    def voting(self, task: str, samples: int = 3,
               worker: WorkerFn | None = None) -> PatternResult:
        samples = bounded(samples, 2, 7, 3)
        steps: list[dict] = []

        def _sample(i: int) -> str:
            if worker is not None:
                return str(worker(task))
            return call_text(
                self.model,
                "Answer the task independently and completely. Do not hedge; "
                "commit to your best answer.",
                task,
            )

        with ThreadPoolExecutor(max_workers=min(samples, self.max_workers)) as pool:
            answers = list(pool.map(_sample, range(samples)))

        for i, a in enumerate(answers, 1):
            steps.append({"kind": "vote", "sample": i, "chars": len(a),
                          "ts": now_ms()})

        numbered = "\n\n".join(f"CANDIDATE {i}:\n{a[:4000]}"
                                for i, a in enumerate(answers, 1))
        try:
            output = call_text(
                self.model, self.JUDGE_SYSTEM,
                f"TASK: {task}\n{numbered}\n\nPick the strongest candidate or "
                "merge the best parts into one final answer.",
            )
        except Exception as exc:
            return PatternResult(success=False, error=str(exc), steps=steps)
        return PatternResult(success=True, output=output, steps=steps,
                             metadata={"samples": samples})

    def run(self, task: str, mode: str = "sectioning", **kwargs: Any) -> PatternResult:
        if mode == "voting":
            return self.voting(task, samples=int(kwargs.get("samples", 3)),
                               worker=kwargs.get("worker"))
        return self.sectioning(task, n=int(kwargs.get("n", 3)),
                               worker=kwargs.get("worker"))
