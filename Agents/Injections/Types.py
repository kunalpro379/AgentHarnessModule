from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

InjectionTrigger = str | Callable[["InjectionContext"], bool]

TriggerCallback = Callable[["InjectionContext"], "str | None"]


@dataclass
class InjectionContext:
    messages: list[dict] = field(default_factory=list)
    state: Any = None
    agent: Any = None
    step: int = 0


def is_user_turn(messages: list[dict]) -> bool:
    if not messages:
        return False
    last = messages[-1]
    if last.get("role") != "user":
        return False
    return not last.get("tool_calls")


def trigger_matches(trigger: InjectionTrigger,
                    ctx: InjectionContext) -> bool:
    if trigger == "everyTurn":
        return True
    if trigger == "userTurn":
        return is_user_turn(ctx.messages)
    if callable(trigger):
        try:
            return bool(trigger(ctx))
        except Exception:
            return False
    return True
