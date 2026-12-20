from __future__ import annotations

import json
from typing import Any

from Agents.Agents.Experimental.steering.action import (
    Guide,
    Interrupt,
    Proceed,
    ToolSteeringAction,
)
from Agents.Agents.Experimental.steering.handler import SteeringHandler
from Agents.LLM.Model import ModelProvider, with_retries
from Agents.Types.Messages import ModelResponse


class LLMSteeringHandler(SteeringHandler):
    """Steering handler that asks an LLM whether to proceed/guide/interrupt."""

    name = "llm_steering"

    SYSTEM = (
        "You are a steering evaluator for an agent. Decide how the agent "
        "should proceed. Respond with JSON only: "
        "{\"decision\": \"proceed\"|\"guide\"|\"interrupt\", \"reason\": \"...\"}. "
        "Use 'guide' to redirect with specific feedback, 'interrupt' only "
        "when human approval is truly required."
    )

    def __init__(self, model: ModelProvider, system_prompt: str = "",
                 context_providers=None):
        super().__init__(context_providers)
        self.model = model
        self.system_prompt = system_prompt or self.SYSTEM

    def _decide(self, prompt: str) -> tuple[str, str]:
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": prompt[:8000]},
        ]
        resp: ModelResponse = with_retries(lambda: self.model.complete(messages, []))
        raw = (resp.text or "").strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            s, e = raw.find("{"), raw.rfind("}")
            data = json.loads(raw[s:e + 1]) if s != -1 and e > s else {}
        decision = str(data.get("decision", "proceed")).lower()
        reason = str(data.get("reason", ""))
        return decision, reason

    def steer_before_tool(self, tool_use: dict[str, Any],
                          **kwargs: Any) -> ToolSteeringAction:
        try:
            decision, reason = self._decide(
                f"TOOL CALL about to execute:\n{json.dumps(tool_use, ensure_ascii=False)[:4000]}\n\n"
                f"CONTEXT: {json.dumps(self.steering_context.data, ensure_ascii=False, default=str)[:2000]}\n\n"
                "Should the tool proceed, be guided away, or interrupt for human?")
        except Exception:
            return Proceed(reason="steering eval failed; allowing")
        if decision == "guide":
            return Guide(reason=reason or "redirected by steering")
        if decision == "interrupt":
            return Interrupt(reason=reason or "human input required")
        return Proceed(reason=reason or "allowed")

    def steer_after_model(self, message: str, stop_reason: str = "",
                          **kwargs: Any) -> Any:
        from Agents.Agents.Experimental.steering.action import ModelSteeringAction
        try:
            decision, reason = self._decide(
                f"MODEL RESPONSE (stop={stop_reason}):\n{message[:6000]}\n\n"
                f"CONTEXT: {json.dumps(self.steering_context.data, ensure_ascii=False, default=str)[:2000]}\n\n"
                "Accept the response (proceed) or discard+retry with guidance?")
        except Exception:
            from Agents.Agents.Experimental.steering.action import Proceed as _P
            return _P(reason="steering eval failed; accepting")
        if decision == "guide":
            return Guide(reason=reason or "retry with this guidance")
        return Proceed(reason=reason or "accepted")
