from __future__ import annotations

import copy
from typing import Any, Callable

from .Types import InjectionContext, InjectionTrigger, trigger_matches

RenderContent = Callable[[InjectionContext], "str | None"]


def _last_user_index(messages: list[dict]) -> int:
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "user":
            return i
    return -1


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(p.get("text", "")) if isinstance(p, dict) else str(p)
                       for p in content)
    return str(content or "")


def _set_content(message: dict, text: str) -> None:
    message["content"] = text


def inject_into_messages(messages: list[dict], text: str,
                         mode: str = "append") -> list[dict]:
    """Return a copy of messages with text folded into the latest user turn."""
    if not text:
        return messages
    out = copy.deepcopy(messages)
    idx = _last_user_index(out)
    if idx < 0:
        out.append({"role": "user", "content": text})
        return out
    msg = out[idx]
    existing = _content_text(msg.get("content"))
    if mode == "prepend":
        _set_content(msg, f"{text}\n\n{existing}".strip())
    else:
        _set_content(msg, f"{existing}\n\n{text}".strip())
    return out


class InjectionMiddleware:
    """Middleware input-stage that folds rendered text into the latest
    user message ephemerally — durable history is never mutated."""

    name = "injection"

    def __init__(self, render_content: RenderContent,
                 trigger: InjectionTrigger = "everyTurn",
                 mode: str = "append",
                 tag: str = "injected") -> None:
        self.render_content = render_content
        self.trigger = trigger
        self.mode = mode
        self.tag = tag

    def input(self, stage: str, context: Any):
        if stage != "invoke_model":
            return None
        ctx = InjectionContext(messages=list(context.messages),
                               state=getattr(context, "invocation_state", {}),
                               agent=getattr(context, "agent", None),
                               step=getattr(context, "step", 0))
        if not trigger_matches(self.trigger, ctx):
            return None
        try:
            text = self.render_content(ctx)
        except Exception:
            return None
        if not text:
            return None
        wrapped = f"<{self.tag}>\n{text}\n</{self.tag}>"
        context.messages = inject_into_messages(
            context.messages, wrapped, mode=self.mode)
        return context


def create_injection_middleware(render_content: RenderContent,
                                trigger: InjectionTrigger = "everyTurn",
                                mode: str = "append",
                                tag: str = "injected"
                                ) -> InjectionMiddleware:
    return InjectionMiddleware(render_content, trigger=trigger,
                               mode=mode, tag=tag)
