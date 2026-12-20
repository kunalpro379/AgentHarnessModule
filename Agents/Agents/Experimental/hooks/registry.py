from __future__ import annotations

import logging
from typing import Any, Callable

from Agents.Agents.Experimental.hooks.events import HookEvent

logger = logging.getLogger(__name__)

Callback = Callable[[HookEvent], Any]


class HookRegistry:
    """Synchronous hook registry: event kind -> ordered callbacks."""

    def __init__(self) -> None:
        self._callbacks: dict[type[HookEvent], list[Callback]] = {}
        self._kind_callbacks: dict[str, list[Callback]] = {}

    def on(self, event_cls: type[HookEvent], fn: Callback) -> Callback:
        self._callbacks.setdefault(event_cls, []).append(fn)
        return fn

    def on_kind(self, kind: str, fn: Callback) -> Callback:
        self._kind_callbacks.setdefault(kind, []).append(fn)
        return fn

    def emit(self, event: HookEvent) -> list[Any]:
        results: list[Any] = []
        for fn in self._callbacks.get(type(event), []):
            try:
                results.append(fn(event))
            except Exception as exc:
                logger.debug("hook %s failed: %s", type(event).__name__, exc)
        for fn in self._kind_callbacks.get(event.kind, []):
            try:
                results.append(fn(event))
            except Exception as exc:
                logger.debug("hook %s failed: %s", event.kind, exc)
        return results

    def before_model_call(self, **data: Any) -> list[Any]:
        from Agents.Agents.Experimental.hooks.events import BeforeModelCallEvent
        return self.emit(BeforeModelCallEvent(**data))

    def after_model_call(self, **data: Any) -> list[Any]:
        from Agents.Agents.Experimental.hooks.events import AfterModelCallEvent
        return self.emit(AfterModelCallEvent(**data))

    def before_tool_call(self, **data: Any) -> list[Any]:
        from Agents.Agents.Experimental.hooks.events import BeforeToolCallEvent
        return self.emit(BeforeToolCallEvent(**data))

    def after_tool_call(self, **data: Any) -> list[Any]:
        from Agents.Agents.Experimental.hooks.events import AfterToolCallEvent
        return self.emit(AfterToolCallEvent(**data))
