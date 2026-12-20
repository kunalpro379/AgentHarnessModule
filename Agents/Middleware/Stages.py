from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class InvokeModelContext:
    agent: Any = None
    messages: list[dict] = field(default_factory=list)
    tools: list[dict] = field(default_factory=list)
    model: Any = None
    step: int = 0
    invocation_state: dict = field(default_factory=dict)


@dataclass
class ExecuteToolContext:
    agent: Any = None
    tool_name: str = ""
    arguments: dict = field(default_factory=dict)
    step: int = 0
    invocation_state: dict = field(default_factory=dict)


STAGES = {"invoke_model": InvokeModelContext, "execute_tool": ExecuteToolContext}
