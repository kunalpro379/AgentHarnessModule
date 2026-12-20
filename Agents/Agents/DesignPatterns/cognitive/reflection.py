from __future__ import annotations

import json
from typing import Any

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider


class ReflectionAgent:
    """A5 Reflection — generate, self-critique and revise until acceptable."""

    name = "reflection_agent"

    CRITIQUE_SYSTEM = (
        "You are a strict critic. Review the draft against the task and "
        "respond with JSON: {\"verdict\": \"pass\"|\"revise\", "
        "\"issues\": [\"...\"], \"revision_instructions\": \"...\"}. "
        "Pass only when the draft fully satisfies the task."
    )

    def __init__(self, model: ModelProvider, max_rounds: int = 3,
                 rubric: str = ""):
        self.model = model
        self.max_rounds = bounded(max_rounds, 1, 6, 3)
        self.rubric = rubric or "correctness, completeness, clarity, safety"

    def run(self, task: str, draft: str | None = None,
            **kwargs: Any) -> PatternResult:
        steps: list[dict] = []
        current = draft or call_text(
            self.model,
            "Produce a high-quality answer to the task. Output only the deliverable.",
            task,
        )

        for rnd in range(1, self.max_rounds + 1):
            verdict_raw = call_json(
                self.model, self.CRITIQUE_SYSTEM,
                f"TASK: {task}\nRUBRIC: {self.rubric}\nDRAFT:\n{current[:8000]}",
            )
            verdict = str(verdict_raw.get("verdict", "")).lower()
            rec = {
                "round": rnd,
                "kind": "critique",
                "verdict": verdict,
                "issues": verdict_raw.get("issues", []),
                "ts": now_ms(),
            }
            steps.append(rec)
            if verdict == "pass":
                return PatternResult(success=True, output=current, steps=steps,
                                     metadata={"rounds": rnd})

            instructions = str(verdict_raw.get("revision_instructions", ""))
            current = call_text(
                self.model,
                "Revise the draft to fix every listed issue. Output only the "
                "revised deliverable, no commentary.",
                f"TASK: {task}\nISSUES: {json.dumps(verdict_raw.get('issues', []))}\n"
                f"INSTRUCTIONS: {instructions}\nDRAFT:\n{current[:8000]}",
            )
            steps.append({"round": rnd, "kind": "revise", "ts": now_ms()})

        return PatternResult(
            success=False,
            output=current,
            steps=steps,
            error=f"did not pass critique within {self.max_rounds} rounds",
            metadata={"rounds": self.max_rounds},
        )
