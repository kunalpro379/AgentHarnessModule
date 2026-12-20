from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider

Scorer = Callable[[Any, Any], tuple[float, str]]


class VerificationLoop:
    """D1 Verification loop — rubric score, revise until pass or budget out."""

    name = "verification_loop"

    GRADE_SYSTEM = (
        "Score the candidate output against each rubric criterion. "
        "Respond with JSON: {{\"scores\": [{{\"criterion\": \"...\", \"score\": 0-10, "
        "\"note\": \"...\"}}], \"overall\": 0-10, \"feedback\": \"...\"}}."
    )

    REVISE_SYSTEM = (
        "Improve the output to satisfy the rubric feedback. Output only the "
        "revised deliverable."
    )

    def __init__(self, model: ModelProvider, rubric: list[str] | None = None,
                 pass_score: float = 8.0, max_iterations: int = 3,
                 scorer: Scorer | None = None):
        self.model = model
        self.rubric = rubric or ["correctness", "completeness", "clarity"]
        self.pass_score = pass_score
        self.max_iterations = bounded(max_iterations, 1, 6, 3)
        self.scorer = scorer

    def _grade(self, task: str, candidate: Any) -> dict[str, Any]:
        if self.scorer is not None:
            score, note = self.scorer(task, candidate)
            return {"overall": score, "feedback": note, "scores": []}
        return call_json(
            self.model, self.GRADE_SYSTEM,
            f"TASK: {task}\nRUBRIC: {json.dumps(self.rubric)}\n"
            f"CANDIDATE:\n{str(candidate)[:8000]}",
        )

    def run(self, task: str, candidate_fn: Callable[[str], Any] | None = None,
            initial: Any = None, **kwargs: Any) -> PatternResult:
        steps: list[dict] = []
        candidate = initial
        if candidate is None:
            if candidate_fn is None:
                candidate = call_text(
                    self.model,
                    "Produce the best possible answer to the task.", task)
            else:
                candidate = candidate_fn(task)

        for it in range(1, self.max_iterations + 1):
            try:
                grade = self._grade(task, candidate)
            except Exception as exc:
                return PatternResult(success=False, error=f"grading failed: {exc}",
                                     steps=steps, output=candidate)
            overall = float(grade.get("overall", 0) or 0)
            steps.append({"kind": "grade", "iteration": it, "score": overall,
                          "feedback": str(grade.get("feedback", ""))[:300],
                          "ts": now_ms()})
            if overall >= self.pass_score:
                return PatternResult(success=True, output=candidate, steps=steps,
                                     metadata={"score": overall,
                                               "iterations": it})
            feedback = str(grade.get("feedback", ""))
            try:
                candidate = call_text(
                    self.model, self.REVISE_SYSTEM,
                    f"TASK: {task}\nRUBRIC FEEDBACK: {feedback}\n"
                    f"CURRENT OUTPUT:\n{str(candidate)[:8000]}",
                )
            except Exception as exc:
                return PatternResult(success=False, error=str(exc), steps=steps,
                                     output=candidate)
            steps.append({"kind": "revise", "iteration": it, "ts": now_ms()})

        return PatternResult(success=False, output=candidate, steps=steps,
                             error=f"did not reach pass score {self.pass_score}",
                             metadata={"final_score": overall})
