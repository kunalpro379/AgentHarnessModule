from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from Agents.Prompts import load_instructions
from Agents.Types.Messages import Message
from .Tokens import count_message_tokens, count_tokens

Section = Callable[[Any], str]


@dataclass
class Context:
    messages: list[dict]
    tools: list[dict]
    breakdown: dict[str, int] = field(default_factory=dict)

    @property
    def tokens(self) -> int:
        return sum(self.breakdown.values())


def task_section(state: Any) -> str:
    lines = [f"Task: {state.task}"]
    if getattr(state, "step", 0):
        lines.append(f"Step: {state.step}")
    plan = getattr(state, "plan", None)
    if plan is not None and plan.steps:
        lines.append("Plan:\n" + plan.render())
    return "\n".join(lines)


def git_status_section(state: Any) -> str:
    ws = Path(getattr(state, "workspace", "."))
    try:
        out = subprocess.run(["git", "status", "--short"], cwd=ws,
                             capture_output=True, text=True, errors="replace", timeout=5)
        status = out.stdout.strip()
    except Exception:
        status = ""
    return f"Git status:\n{status}" if status else ""


def repo_section(max_map_tokens: int = 2048) -> Section:
    def build(state: Any) -> str:
        from Agents.Tools.RepoMap import build_repo_map
        root = Path(getattr(state, "workspace", "."))
        task = getattr(state, "task", "")
        try:
            return build_repo_map(root, max_tokens=max_map_tokens, focus=task)
        except Exception:
            return ""
    return build


class ContextBuilder:
    def __init__(self, instructions: str | None = None,
                 sections: dict[str, Section] | None = None):
        self.instructions = instructions if instructions is not None else load_instructions()
        self.sections = dict(sections or {})

    def add_section(self, name: str, fn: Section) -> None:
        self.sections[name] = fn

    def build(self, state: Any, history: list[Message], tools: list[dict]) -> Context:
        parts: dict[str, str] = {"instructions": self.instructions}
        for name, fn in self.sections.items():
            try:
                text = fn(state)
            except Exception:
                text = ""
            if text:
                parts[name] = text
        parts["task"] = task_section(state)
        system = "\n\n".join(parts.values())
        history_dicts = [m.to_dict() for m in history]
        breakdown = {name: count_tokens(text) for name, text in parts.items()}
        breakdown["tools"] = count_tokens(json.dumps(tools, default=str))
        breakdown["history"] = count_message_tokens(history_dicts)
        return Context([{"role": "system", "content": system}] + history_dicts, tools, breakdown)
