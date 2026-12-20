from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class HookEvent:
    kind: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class BeforeModelCallEvent(HookEvent):
    def __init__(self, **data: Any):
        super().__init__("before_model_call", data)


@dataclass
class AfterModelCallEvent(HookEvent):
    def __init__(self, **data: Any):
        super().__init__("after_model_call", data)


@dataclass
class BeforeToolCallEvent(HookEvent):
    def __init__(self, **data: Any):
        super().__init__("before_tool_call", data)


@dataclass
class AfterToolCallEvent(HookEvent):
    def __init__(self, **data: Any):
        super().__init__("after_tool_call", data)


@dataclass
class BeforeInvocationEvent(HookEvent):
    def __init__(self, **data: Any):
        super().__init__("before_invocation", data)


@dataclass
class AfterInvocationEvent(HookEvent):
    def __init__(self, **data: Any):
        super().__init__("after_invocation", data)
