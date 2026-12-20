from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider

CodeRunner = Callable[[str], tuple[bool, str]]


class CodeActionAgent:
    """B4 Code-Action — express the action as code, run in a sandbox callable."""

    name = "code_action"

    SYSTEM = (
        "Write a single Python program that accomplishes the task. "
        "Constraints: standard library only unless a sandbox provides more; "
        "print() the final result; no network unless the task requires it. "
        "Respond with JSON: {{\"code\": \"...\", \"explanation\": \"...\"}}."
    )

    def __init__(self, model: ModelProvider, runner: CodeRunner,
                 max_attempts: int = 2):
        self.model = model
        self.runner = runner
        self.max_attempts = bounded(max_attempts, 1, 4, 2)

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        steps: list[dict] = []
        context = ""
        last_error = ""

        for attempt in range(1, self.max_attempts + 1):
            user = f"TASK: {task}"
            if context:
                user += f"\n\nPREVIOUS ATTEMPT FAILED:\n{context[:4000]}"
            try:
                plan = call_json(self.model, self.SYSTEM, user)
            except Exception as exc:
                return PatternResult(success=False, error=f"codegen failed: {exc}",
                                     steps=steps)

            code = str(plan.get("code", "")) if isinstance(plan, dict) else str(plan)
            ok, output = self.runner(code)
            steps.append({
                "kind": "execute", "attempt": attempt, "ok": ok,
                "code": code[:2000], "output": str(output)[:2000], "ts": now_ms(),
            })
            if ok:
                return PatternResult(
                    success=True,
                    output={"code": code, "result": output,
                            "explanation": plan.get("explanation", "") if isinstance(plan, dict) else ""},
                    steps=steps,
                )
            last_error = str(output)
            context = f"CODE:\n{code}\nERROR/OUTPUT:\n{output}"

        return PatternResult(success=False, error=last_error or "code failed",
                             steps=steps)
