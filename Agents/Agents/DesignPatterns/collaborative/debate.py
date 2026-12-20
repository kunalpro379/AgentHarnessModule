from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider

AgentFn = Callable[[str, str], Any]


class DebatePanel:
    """C6 Debate / Actor-Critic — producer vs challengers, converge by judge."""

    name = "debate_panel"

    CRITIC_SYSTEM = (
        "You are critic {idx}. Attack the draft's weakest claims: find factual "
        "errors, missing cases, unsafe advice and logical gaps. Be specific. "
        "Respond with JSON: {{\"critiques\": [\"...\"], \"score\": 0-100}}."
    )

    REVISE_SYSTEM = (
        "Revise the draft to resolve every critique. Keep what was correct, "
        "fix or remove what was not. Output only the revised deliverable."
    )

    JUDGE_SYSTEM = (
        "Decide whether the revised draft is acceptable. Respond with JSON: "
        "{{\"verdict\": \"pass\"|\"continue\", \"reason\": \"...\"}}. "
        "Pass only when critiques are substantively addressed."
    )

    def __init__(self, model: ModelProvider, critics: int = 2,
                 max_rounds: int = 3, agent_fn: AgentFn | None = None):
        self.model = model
        self.critics = bounded(critics, 1, 4, 2)
        self.max_rounds = bounded(max_rounds, 1, 5, 3)
        self.agent_fn = agent_fn

    def _produce(self, task: str, feedback: str = "") -> str:
        if self.agent_fn is not None:
            return str(self.agent_fn(task, feedback))
        sys_prompt = ("Produce the best possible answer to the task. Output "
                      "only the deliverable.")
        user = task if not feedback else f"TASK: {task}\nFEEDBACK TO ADDRESS:\n{feedback}"
        return call_text(self.model, sys_prompt, user)

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        steps: list[dict] = []
        draft = self._produce(task)

        for rnd in range(1, self.max_rounds + 1):
            critiques: list[dict] = []
            for c in range(1, self.critics + 1):
                try:
                    data = call_json(
                        self.model,
                        self.CRITIC_SYSTEM.format(idx=c),
                        f"TASK: {task}\nDRAFT:\n{draft[:8000]}",
                    )
                except Exception as exc:
                    data = {"critiques": [f"critic error: {exc}"], "score": 0}
                critiques.append(data)
                steps.append({"kind": "critique", "round": rnd, "critic": c,
                              "score": data.get("score"), "ts": now_ms()})

            all_critiques = [x for c in critiques for x in c.get("critiques", [])]
            feedback = json.dumps(all_critiques, ensure_ascii=False)[:6000]

            try:
                verdict = call_json(
                    self.model, self.JUDGE_SYSTEM,
                    f"TASK: {task}\nCRITIQUES:\n{feedback}\nDRAFT:\n{draft[:6000]}",
                )
            except Exception:
                verdict = {"verdict": "continue", "reason": "judge unavailable"}
            steps.append({"kind": "judge", "round": rnd,
                          "verdict": verdict.get("verdict"), "ts": now_ms()})
            if str(verdict.get("verdict", "")).lower() == "pass":
                return PatternResult(success=True, output=draft, steps=steps,
                                     metadata={"rounds": rnd})

            draft = self._produce(task, feedback)
            steps.append({"kind": "revise", "round": rnd, "ts": now_ms()})

        return PatternResult(success=False, output=draft, steps=steps,
                             error=f"debate did not converge in {self.max_rounds} rounds")
