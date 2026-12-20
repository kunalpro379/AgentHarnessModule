from __future__ import annotations

import json
from typing import Any

from Agents.Agents.DesignPatterns._base import (
    PatternResult, ToolExecutor, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider
from Agents.Types.Messages import ModelResponse, ToolCall


class ReActAgent:
    """A2 ReAct — interleaved reasoning, tool calls and observations."""

    name = "react_agent"

    SYSTEM = (
        "You are a ReAct agent. For each turn respond with EXACTLY one JSON object:\n"
        '{"thought": "...", "action": "tool_name", "arguments": {...}}\n'
        'or {"thought": "...", "action": "final", "answer": "..."} when done.\n'
        "Available tools:\n{tools}\n"
        "Never invent tool results; wait for observations."
    )

    def __init__(self, model: ModelProvider, tools: list[dict] | None = None,
                 executor: ToolExecutor | None = None,
                 max_steps: int = 12):
        self.model = model
        self.tools = tools or []
        self.executor = executor or (lambda name, args: f"error: no executor for {name}")
        self.max_steps = bounded(max_steps, 1, 50, 12)

    def _prompt(self) -> str:
        tools_doc = json.dumps(
            [{"name": t.get("name"), "description": t.get("description", ""),
              "parameters": t.get("parameters") or t.get("input_schema") or {}}
             for t in self.tools],
            ensure_ascii=False)
        return self.SYSTEM.replace("{tools}", tools_doc)

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        history: list[dict] = []
        steps: list[dict] = []
        system = self._prompt()

        for i in range(1, self.max_steps + 1):
            transcript = "\n".join(
                f"{h['role']}: {h['content']}" for h in history
            ) or task
            user = f"TASK: {task}\n\nTRANSCRIPT:\n{transcript}\n\nNext step JSON:"
            try:
                decision = call_json(self.model, system, user)
            except Exception as exc:
                steps.append({"step": i, "kind": "error", "error": str(exc)})
                return PatternResult(success=False, error=str(exc), steps=steps)

            thought = str(decision.get("thought", ""))
            action = str(decision.get("action", "")).strip()
            step_rec = {"step": i, "kind": "decide", "thought": thought, "action": action}

            if action in ("final", "answer", "done", ""):
                answer = decision.get("answer") or decision.get("final") or thought
                step_rec["kind"] = "final"
                steps.append(step_rec)
                return PatternResult(success=True, output=answer, steps=steps)

            args = decision.get("arguments") or decision.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            try:
                observation = self.executor(action, args)
            except Exception as exc:
                observation = f"tool error: {exc}"
            step_rec["kind"] = "act"
            step_rec["arguments"] = args
            step_rec["observation"] = str(observation)[:2000]
            steps.append(step_rec)
            history.append({"role": "assistant", "content": json.dumps(decision, ensure_ascii=False)})
            history.append({"role": "tool", "content": str(observation)[:4000]})

        return PatternResult(
            success=False,
            error=f"max_steps ({self.max_steps}) reached",
            steps=steps,
            metadata={"unfinished": True},
        )
