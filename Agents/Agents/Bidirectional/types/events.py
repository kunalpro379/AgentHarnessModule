from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from Agents.Agents.Bidirectional.types.content import AudioDelta, BidiMessage


@dataclass
class BidiEvent:
    kind: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ConnectionStartEvent(BidiEvent):
    def __init__(self, connection_id: str = "", model: str = "", **data: Any):
        super().__init__("connection_start",
                         {"connection_id": connection_id, "model": model, **data})


@dataclass
class ConnectionStopEvent(BidiEvent):
    def __init__(self, reason: str = "", **data: Any):
        super().__init__("connection_stop", {"reason": reason, **data})


@dataclass
class ResponseStartEvent(BidiEvent):
    def __init__(self, response_id: str = "", **data: Any):
        super().__init__("response_start", {"response_id": response_id, **data})


@dataclass
class ResponseStopEvent(BidiEvent):
    def __init__(self, response_id: str = "", **data: Any):
        super().__init__("response_stop", {"response_id": response_id, **data})


@dataclass
class AudioStreamEvent(BidiEvent):
    def __init__(self, delta: AudioDelta, **data: Any):
        super().__init__("audio_delta", {"delta": delta, **data})


@dataclass
class TextStreamEvent(BidiEvent):
    def __init__(self, delta: str, role: Literal["user", "assistant"] = "assistant",
                 **data: Any):
        super().__init__("text_delta", {"delta": delta, "role": role, **data})


@dataclass
class TranscriptEvent(BidiEvent):
    def __init__(self, message: BidiMessage, **data: Any):
        super().__init__("transcript", {"message": message, **data})


@dataclass
class BargeInEvent(BidiEvent):
    def __init__(self, **data: Any):
        super().__init__("barge_in", data)


@dataclass
class ToolUseGroupEvent(BidiEvent):
    def __init__(self, tool_calls: list[dict[str, Any]], **data: Any):
        super().__init__("tool_use_group", {"tool_calls": tool_calls, **data})


@dataclass
class UsageEvent(BidiEvent):
    def __init__(self, prompt_tokens: int = 0, completion_tokens: int = 0, **data: Any):
        super().__init__("usage", {"prompt_tokens": prompt_tokens,
                                   "completion_tokens": completion_tokens, **data})


@dataclass
class ErrorEvent(BidiEvent):
    def __init__(self, error: str = "", **data: Any):
        super().__init__("error", {"error": error, **data})
