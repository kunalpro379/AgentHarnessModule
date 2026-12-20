from __future__ import annotations

from typing import Any, Callable


class Hook:
    name = "hook"
    events: set[str] = set()

    def handle(self, event: Any) -> str:
        return ""


class HookRegistry:
    def __init__(self):
        self._hooks: list[Hook] = []

    def register(self, hook: Hook) -> None:
        self._hooks.append(hook)

    def dispatch(self, event_type: str, event: Any) -> str:
        out = []
        for hook in self._hooks:
            if not hook.events or event_type in hook.events:
                try:
                    text = hook.handle(event)
                except Exception as e:
                    text = f"[hook {hook.name} error: {type(e).__name__}: {e}]"
                if text:
                    out.append(text)
        return "\n".join(out)

    def subscriber(self):
        def on_event(ev) -> None:
            self.dispatch(ev.type, ev)
        return on_event
