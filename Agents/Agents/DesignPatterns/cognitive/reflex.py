from __future__ import annotations

from typing import Any

from Agents.Agents.DesignPatterns._base import PatternResult, call_text
from Agents.LLM.Model import ModelProvider


class ReflexAgent:
    """A1 Reflex Agent — single model call, no loop, no state."""

    name = "reflex_agent"

    def __init__(self, model: ModelProvider, system_prompt: str = ""):
        self.model = model
        self.system_prompt = system_prompt or (
            "You are a direct-response assistant. Answer the request "
            "concisely and accurately. Do not ask questions."
        )

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        steps = [{"kind": "call", "ts": kwargs.get("ts") or 0}]
        try:
            output = call_text(self.model, self.system_prompt, task)
            return PatternResult(success=True, output=output, steps=steps)
        except Exception as exc:
            return PatternResult(success=False, error=str(exc), steps=steps)
