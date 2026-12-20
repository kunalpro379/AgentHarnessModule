from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider

StepFn = Callable[[str, dict[str, Any]], Any]


class ChainPipeline:
    """C1 Sequential chaining — each stage's output feeds the next, with gates."""

    name = "chain_pipeline"

    def __init__(self, model: ModelProvider, stages: list[dict] | None = None,
                 step_fn: StepFn | None = None, max_stages: int = 10):
        self.model = model
        self.stages = stages or []
        self.step_fn = step_fn
        self.max_stages = bounded(max_stages, 1, 30, 10)

    def run_stage(self, stage: dict, payload: Any,
                  history: list[dict]) -> Any:
        instruction = str(stage.get("instruction") or stage.get("prompt") or "")
        gate = stage.get("gate")
        if self.step_fn is not None:
            out = self.step_fn(instruction, {"input": payload, "history": history,
                                             "stage": stage})
        else:
            out = call_text(
                self.model,
                f"You are stage '{stage.get('name', 'step')}' of a pipeline. "
                f"INSTRUCTION: {instruction}\nProduce only this stage's output.",
                f"INPUT:\n{json.dumps(payload, ensure_ascii=False, default=str)[:8000]}\n"
                f"HISTORY:\n{json.dumps(history, ensure_ascii=False, default=str)[:4000]}",
            )
        if gate:
            verdict = call_text(
                self.model,
                "Validate this stage output against the gate. Reply PASS or "
                "FAIL: <reason>.",
                f"GATE: {gate}\nOUTPUT:\n{str(out)[:4000]}",
            )
            if not verdict.strip().upper().startswith("PASS"):
                raise ValueError(f"gate failed: {verdict[:200]}")
        return out

    def run(self, task: str, input_data: Any = None,
            stages: list[dict] | None = None, **kwargs: Any) -> PatternResult:
        pipeline = (stages or self.stages)[: self.max_stages]
        if not pipeline:
            return PatternResult(success=False, error="no stages defined")

        steps: list[dict] = []
        payload = input_data if input_data is not None else task
        history: list[dict] = []
        for idx, stage in enumerate(pipeline, 1):
            name = str(stage.get("name") or f"stage_{idx}")
            try:
                out = self.run_stage(stage, payload, history)
            except Exception as exc:
                steps.append({"stage": idx, "name": name, "ok": False,
                              "error": str(exc), "ts": now_ms()})
                return PatternResult(success=False, error=f"stage {name}: {exc}",
                                     steps=steps, output=payload)
            steps.append({"stage": idx, "name": name, "ok": True,
                          "output": str(out)[:1000], "ts": now_ms()})
            history.append({"stage": name, "output": str(out)[:2000]})
            payload = out
        return PatternResult(success=True, output=payload, steps=steps)
