from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, WorkerFn, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider


class TreeSearchPlanner:
    """A6 Tree-of-Thoughts lite — explore N candidate branches, score, keep best."""

    name = "tree_search"

    BRANCH_SYSTEM = (
        "Propose {n} DISTINCT solution approaches for the task. "
        "Respond with JSON: {{\"branches\": [{{\"id\": 1, \"approach\": \"...\", "
        "\"steps\": [\"...\"], \"risks\": \"...\"}}]}}."
    )

    EVAL_SYSTEM = (
        "Score this candidate solution for the task on a 0-100 scale across "
        "correctness, feasibility and completeness. Respond with JSON: "
        "{{\"score\": <int>, \"rationale\": \"...\"}}."
    )

    SOLVE_SYSTEM = (
        "Execute this chosen approach and produce the final deliverable. "
        "Be concrete and complete."
    )

    def __init__(self, model: ModelProvider, branches: int = 3,
                 solve_fn: WorkerFn | None = None):
        self.model = model
        self.branches = bounded(branches, 2, 6, 3)
        self.solve_fn = solve_fn

    def _score(self, task: str, candidate: dict) -> tuple[int, str]:
        data = call_json(
            self.model, self.EVAL_SYSTEM,
            f"TASK: {task}\nCANDIDATE:\n{json.dumps(candidate, ensure_ascii=False)[:4000]}",
        )
        try:
            score = int(data.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        return max(0, min(100, score)), str(data.get("rationale", ""))

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        steps: list[dict] = []
        try:
            plan = call_json(
                self.model,
                self.BRANCH_SYSTEM.format(n=self.branches),
                task,
            )
        except Exception as exc:
            return PatternResult(success=False, error=f"branching failed: {exc}")

        candidates = plan.get("branches") if isinstance(plan, dict) else plan
        if not isinstance(candidates, list) or not candidates:
            return PatternResult(success=False, error="no branches proposed")
        candidates = candidates[: self.branches]

        scored = []
        for idx, cand in enumerate(candidates, 1):
            score, rationale = self._score(task, cand)
            scored.append({"index": idx, "candidate": cand,
                           "score": score, "rationale": rationale})
            steps.append({"kind": "score", "branch": idx, "score": score,
                          "ts": now_ms()})

        best = max(scored, key=lambda s: s["score"])
        steps.append({"kind": "select", "branch": best["index"],
                      "score": best["score"], "ts": now_ms()})

        try:
            if self.solve_fn is not None:
                output = self.solve_fn(best["candidate"])
            else:
                output = call_text(
                    self.model, self.SOLVE_SYSTEM,
                    f"TASK: {task}\nCHOSEN APPROACH:\n"
                    f"{json.dumps(best['candidate'], ensure_ascii=False)}",
                )
        except Exception as exc:
            return PatternResult(success=False, error=str(exc), steps=steps,
                                 metadata={"scored": scored})

        return PatternResult(
            success=True,
            output=output,
            steps=steps,
            metadata={"scored": scored, "chosen": best["index"]},
        )
