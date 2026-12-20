from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from Agents.LLM.Model import ModelProvider, with_retries
from Agents.Types.Messages import ModelResponse


@dataclass
class PatternResult:
    success: bool
    output: Any = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "output": self.output,
            "steps": self.steps,
            "error": self.error,
            "metadata": self.metadata,
        }


def now_ms() -> int:
    return int(time.time() * 1000)


def call_text(model: ModelProvider, system: str, user: str,
              tools: list[dict] | None = None) -> str:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    resp: ModelResponse = with_retries(lambda: model.complete(messages, tools or []))
    return (resp.text or "").strip()


def extract_json(text: str) -> Any:
    text = (text or "").strip()
    if not text:
        raise ValueError("empty model response")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    candidate = fence.group(1).strip() if fence else text
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = candidate.find(opener)
        end = candidate.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(candidate[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError(f"no JSON found in response: {text[:200]!r}")


def call_json(model: ModelProvider, system: str, user: str,
              tools: list[dict] | None = None) -> Any:
    return extract_json(call_text(model, system, user, tools))


def bounded(value: int, lo: int, hi: int, default: int) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


ToolExecutor = Callable[[str, dict[str, Any]], str]
WorkerFn = Callable[[str], Any]
