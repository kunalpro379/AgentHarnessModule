from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    id: str = ""
    raw: str = ""


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class ModelResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    raw: str = ""

    @property
    def final(self) -> bool:
        return not self.tool_calls and not self.parse_errors

    def to_message(self) -> Message:
        return Message("assistant", self.text, tool_calls=list(self.tool_calls))

    def to_dict(self) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": "assistant", "content": self.text}
        if self.tool_calls:
            msg["tool_calls"] = [
                {"id": c.id, "type": "function",
                 "function": {"name": c.name,
                              "arguments": json.dumps(c.arguments, ensure_ascii=False)}}
                for c in self.tool_calls
            ]
        return msg


class ModelError(Exception):
    def __init__(self, message: str, transient: bool = False):
        super().__init__(message)
        self.transient = transient


@dataclass
class Message:
    role: str
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str = ""
    name: str = ""

    def to_dict(self) -> dict[str, Any]:
        if self.role == "assistant":
            return ModelResponse(text=self.content, tool_calls=self.tool_calls).to_dict()
        if self.role == "tool":
            return {"role": "tool", "tool_call_id": self.tool_call_id,
                    "name": self.name, "content": self.content}
        return {"role": self.role, "content": self.content}
