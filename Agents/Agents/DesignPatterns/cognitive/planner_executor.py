from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, now_ms,
)
from Agents.LLM.Model import ModelProvider

StepHandler = Callable[[str, dict[str, Any]], Any]


class PlannerExecutor:
    """A3 Planner-Executor — explicit auditable plan, step-by-step execution."""

    name = "planner_executor"

    PLAN_SYSTEM = (
        "Break the task into an ordered list of concrete steps. "
        "Respond with JSON only: {\"steps\": [{\"id\": 1, \"action\": \"...\", "
        "\"detail\": \"...\", \"verify\": \"optional check\"}]}. "
        "Each step must be independently executable. Max {max_steps} steps."
    )

    EXECUTE_SYSTEM = (
        "You are executing one step of a plan. Produce the concrete result "
        "for this step only. Be concise and factual."
    )

    def __init__(self, model: ModelProvider, max_steps: int = 8,
                 step_handler: StepHandler | None = None):
        self.model = model
        self.max_steps = bounded(max_steps, 1, 20, 8)
        self.step_handler = step_handler

    def _make_plan(self, task: str) -> list[dict]:
        data = call_json(
            self.model,
            self.PLAN_SYSTEM.format(max_steps=self.max_steps),
            task,
        )
        steps = data.get("steps") if isinstance(data, dict) else data
        if not isinstance(steps, list):
            raise ValueError("planner returned no steps")
        return steps[: self.max_steps]

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        steps_out: list[dict] = []
        try:
            plan = self._make_plan(task)
        except Exception as exc:
            return PatternResult(success=False, error=f"planning failed: {exc}")

        results: list[Any] = []
        for idx, step in enumerate(plan, 1):
            action = str(step.get("action", ""))
            detail = str(step.get("detail", ""))
            rec = {"step": idx, "action": action, "detail": detail, "ts": now_ms()}
            try:
                if self.step_handler is not None:
                    out = self.step_handler(action, {"detail": detail, "task": task,
                                                     "prior": results})
                else:
                    out = call_json(
                        self.model, self.EXECUTE_SYSTEM,
                        f"TASK: {task}\nPLAN STEP {idx}: {action} — {detail}\n"
                        f"PRIOR RESULTS: {json.dumps(results, ensure_ascii=False, default=str)[:3000]}",
                    )
                rec["ok"] = True
                rec["output"] = out
                results.append(out)
            except Exception as exc:
                rec["ok"] = False
                rec["error"] = str(exc)
                results.append({"error": str(exc)})
            steps_out.append(rec)

        ok = all(s.get("ok") for s in steps_out)
        return PatternResult(
            success=ok,
            output={"plan": plan, "results": results},
            steps=steps_out,
            error="" if ok else "one or more plan steps failed",
        )
