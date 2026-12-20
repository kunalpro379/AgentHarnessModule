from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class HookOrder:
    SDK_FIRST = -100
    INTERVENTION_OUTPUT = -90
    DEFAULT = 0
    MODEL_ROUTING = 50
    INTERVENTION_INPUT = 90
    SDK_LAST = 100


@dataclass
class HookEvent:
    type: str = ""
    agent: Any = None
    timestamp: float = field(default_factory=__import__("time").time)


@dataclass
class AgentInitializedEvent(HookEvent):
    type: str = "agent_initialized"


@dataclass
class BeforeInvocationEvent(HookEvent):
    type: str = "before_invocation"
    prompt: str = ""


@dataclass
class AfterInvocationEvent(HookEvent):
    type: str = "after_invocation"
    result: Any = None


@dataclass
class BeforeModelCallEvent(HookEvent):
    type: str = "before_model_call"
    messages: list = field(default_factory=list)
    tools: list = field(default_factory=list)
    step: int = 0


@dataclass
class AfterModelCallEvent(HookEvent):
    type: str = "after_model_call"
    response: Any = None
    step: int = 0


@dataclass
class BeforeToolCallEvent(HookEvent):
    type: str = "before_tool_call"
    tool_name: str = ""
    arguments: dict = field(default_factory=dict)
    step: int = 0


@dataclass
class AfterToolCallEvent(HookEvent):
    type: str = "after_tool_call"
    tool_name: str = ""
    output: Any = None
    is_error: bool = False
    step: int = 0


@dataclass
class MessageAddedEvent(HookEvent):
    type: str = "message_added"
    message: Any = None


@dataclass
class ToolResultEvent(HookEvent):
    type: str = "tool_result"
    tool_name: str = ""
    result: str = ""
    is_error: bool = False


EVENT_TYPES = {
    "agent_initialized": AgentInitializedEvent,
    "before_invocation": BeforeInvocationEvent,
    "after_invocation": AfterInvocationEvent,
    "before_model_call": BeforeModelCallEvent,
    "after_model_call": AfterModelCallEvent,
    "before_tool_call": BeforeToolCallEvent,
    "after_tool_call": AfterToolCallEvent,
    "message_added": MessageAddedEvent,
    "tool_result": ToolResultEvent,
}
