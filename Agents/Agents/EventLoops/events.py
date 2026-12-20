from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class LoopMetrics:
    model_calls: int = 0
    tool_calls: int = 0
    tokens_prompt: int = 0
    tokens_completion: int = 0
    retries: int = 0
    started_at: float = 0.0
    ended_at: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.tokens_prompt + self.tokens_completion


@dataclass
class LoopEvent:
    kind: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class StartEvent(LoopEvent):
    def __init__(self, **data: Any):
        super().__init__("start", data)


@dataclass
class ModelCallEvent(LoopEvent):
    def __init__(self, **data: Any):
        super().__init__("model_call", data)


@dataclass
class ModelResponseEvent(LoopEvent):
    def __init__(self, **data: Any):
        super().__init__("model_response", data)


@dataclass
class ToolCallEvent(LoopEvent):
    def __init__(self, **data: Any):
        super().__init__("tool_call", data)


@dataclass
class ToolResultEvent(LoopEvent):
    def __init__(self, **data: Any):
        super().__init__("tool_result", data)


@dataclass
class ThrottleEvent(LoopEvent):
    def __init__(self, delay: float, **data: Any):
        super().__init__("throttle", {"delay": delay, **data})


@dataclass
class StopEvent(LoopEvent):
    def __init__(self, reason: str = "", **data: Any):
        super().__init__("stop", {"reason": reason, **data})
