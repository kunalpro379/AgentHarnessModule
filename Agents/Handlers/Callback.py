from __future__ import annotations

import sys
from typing import Any, Callable


class CallbackHandler:
    """Base handler invoked with (event_type, data) pairs."""

    def __call__(self, event_type: str, data: dict) -> None:
        raise NotImplementedError


class PrintingCallbackHandler(CallbackHandler):
    """Prints assistant text deltas and tool executions to a stream."""

    def __init__(self, stream=None, verbose_tool_use: bool = True) -> None:
        self.stream = stream or sys.stdout
        self.verbose_tool_use = verbose_tool_use
        self.tool_count = 0

    def __call__(self, event_type: str, data: dict) -> None:
        if event_type in ("assistant_delta", "text_delta", "chunk"):
            text = data.get("text") or data.get("delta") or ""
            print(text, end="", file=self.stream, flush=True)
            if data.get("complete"):
                print(file=self.stream)
            return
        if event_type in ("tool_start", "command_exec"):
            self.tool_count += 1
            name = data.get("tool") or data.get("name") or data.get("command", "")
            if self.verbose_tool_use and name:
                print(f"\nTool #{self.tool_count}: {name}", file=self.stream)


class CompositeCallbackHandler(CallbackHandler):
    def __init__(self, handlers: list[CallbackHandler] | None = None) -> None:
        self.handlers = list(handlers or [])

    def add(self, handler: CallbackHandler) -> None:
        self.handlers.append(handler)

    def __call__(self, event_type: str, data: dict) -> None:
        for h in self.handlers:
            try:
                h(event_type, data)
            except Exception:
                continue


def as_emitter(handler: CallbackHandler) -> Callable[[str, dict], None]:
    return lambda ev_type, data: handler(ev_type, data or {})
