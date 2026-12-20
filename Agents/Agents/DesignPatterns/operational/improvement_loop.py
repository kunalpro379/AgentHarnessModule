from __future__ import annotations

import json
from typing import Any

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider


class ImprovementLoop:
    """D6 Trace-driven improvement — mine run traces, propose prompt/tool fixes."""

    name = "improvement_loop"

    ANALYZE_SYSTEM = (
        "Analyze these agent run traces and identify the top recurring failure "
        "or inefficiency patterns. Respond with JSON: "
        "{{\"findings\": [{{\"pattern\": \"...\", \"evidence\": \"...\", "
        "\"suggestion\": \"...\"}}], \"priority\": \"...\"}}."
    )

    REWRITE_SYSTEM = (
        "Rewrite the system prompt to fix the identified issues while keeping "
        "its structure and intent. Output only the new prompt."
    )

    def __init__(self, model: ModelProvider, max_traces: int = 20):
        self.model = model
        self.max_traces = bounded(max_traces, 1, 100, 20)

    def run(self, traces: list[dict[str, Any]],
            current_prompt: str = "", **kwargs: Any) -> PatternResult:
        steps: list[dict] = []
        sample = traces[-self.max_traces:]
        trace_text = json.dumps(sample, ensure_ascii=False, default=str)[:14000]

        try:
            analysis = call_json(
                self.model, self.ANALYZE_SYSTEM,
                f"TRACES:\n{trace_text}",
            )
        except Exception as exc:
            return PatternResult(success=False, error=f"analysis failed: {exc}")

        findings = analysis.get("findings", []) if isinstance(analysis, dict) else []
        steps.append({"kind": "analyze", "findings": len(findings), "ts": now_ms()})

        new_prompt = current_prompt
        if current_prompt and findings:
            try:
                new_prompt = call_text(
                    self.model, self.REWRITE_SYSTEM,
                    f"CURRENT PROMPT:\n{current_prompt[:8000]}\n\n"
                    f"FINDINGS:\n{json.dumps(findings, ensure_ascii=False)[:6000]}",
                )
                steps.append({"kind": "rewrite", "ts": now_ms()})
            except Exception:
                pass

        return PatternResult(
            success=True,
            output={"analysis": analysis, "prompt": new_prompt},
            steps=steps,
            metadata={"traces_used": len(sample)},
        )
