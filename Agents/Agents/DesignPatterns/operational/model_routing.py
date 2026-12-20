from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider


class ModelRouter:
    """D7 Model routing — capability tiers, cheapest-first cascade."""

    name = "model_routing"

    CLASSIFY_SYSTEM = (
        "Classify task complexity into exactly one tier: {tiers}. "
        "Respond with JSON: {{\"tier\": \"...\", \"reason\": \"...\"}}."
    )

    def __init__(self, model: ModelProvider,
                 tiers: list[dict] | None = None,
                 tier_models: dict[str, ModelProvider] | None = None):
        self.model = model
        self.tiers = tiers or [
            {"name": "simple", "description": "factual QA, extraction, formatting"},
            {"name": "standard", "description": "reasoning, summarization, code"},
            {"name": "complex", "description": "planning, multi-step, ambiguity"},
        ]
        self.tier_models = tier_models or {}

    def classify(self, task: str) -> dict[str, Any]:
        tier_doc = "\n".join(
            f"- {t['name']}: {t.get('description', '')}" for t in self.tiers)
        try:
            data = call_json(
                self.model, self.CLASSIFY_SYSTEM.format(tiers=tier_doc), task)
        except Exception:
            return {"tier": self.tiers[-1]["name"], "reason": "fallback"}
        names = {t["name"] for t in self.tiers}
        tier = str(data.get("tier", ""))
        if tier not in names:
            tier = self.tiers[-1]["name"]
        return {"tier": tier, "reason": str(data.get("reason", ""))[:300]}

    def run(self, task: str, escalate_on_fail: bool = True,
            **kwargs: Any) -> PatternResult:
        steps: list[dict] = []
        decision = self.classify(task)
        steps.append({"kind": "classify", **decision, "ts": now_ms()})

        order = [t["name"] for t in self.tiers]
        try:
            start_idx = order.index(decision["tier"])
        except ValueError:
            start_idx = len(order) - 1

        last_error = ""
        for tier in order[start_idx:]:
            provider = self.tier_models.get(tier, self.model)
            try:
                output = call_text(
                    provider,
                    f"Complete the task at '{tier}' capability tier. "
                    "Be accurate and complete.",
                    task,
                )
                steps.append({"kind": "execute", "tier": tier, "ok": True,
                              "ts": now_ms()})
                return PatternResult(success=True, output=output, steps=steps,
                                     metadata={"tier": tier})
            except Exception as exc:
                last_error = str(exc)
                steps.append({"kind": "execute", "tier": tier, "ok": False,
                              "error": last_error, "ts": now_ms()})
                if not escalate_on_fail:
                    break

        return PatternResult(success=False, error=last_error or "all tiers failed",
                             steps=steps)
