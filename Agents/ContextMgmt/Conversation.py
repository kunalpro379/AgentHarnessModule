from __future__ import annotations

from typing import Any, Callable

Summarizer = Callable[[str], str]


class ConversationManager:
    """Base for history management strategies over message dict lists."""

    name = "null"

    def apply(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return messages


class NullConversationManager(ConversationManager):
    name = "null"


class SlidingWindowConversationManager(ConversationManager):
    """Keep system messages + newest N messages; summarize the dropped head."""

    name = "sliding_window"

    def __init__(self, max_messages: int = 40,
                 summarizer: Summarizer | None = None):
        self.max_messages = max(4, max_messages)
        self.summarizer = summarizer

    def apply(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        system = [m for m in messages if m.get("role") == "system"]
        rest = [m for m in messages if m.get("role") != "system"]
        if len(rest) <= self.max_messages:
            return messages
        dropped, keep = rest[:-self.max_messages], rest[-self.max_messages:]
        head = []
        if dropped:
            if self.summarizer:
                try:
                    text = "\n".join(str(m.get("content", ""))[:2000] for m in dropped)
                    head = [{"role": "user",
                             "content": f"[conversation summary]\n{self.summarizer(text)}"}]
                except Exception:
                    head = [{"role": "user",
                             "content": f"[{len(dropped)} earlier messages omitted]"}]
            else:
                head = [{"role": "user",
                         "content": f"[{len(dropped)} earlier messages omitted]"}]
        return system + head + keep


class SummarizingConversationManager(ConversationManager):
    """Compress old turns into a rolling summary once over threshold."""

    name = "summarizing"

    def __init__(self, max_messages: int = 30, summarize_after: int = 20,
                 summarizer: Summarizer | None = None):
        self.max_messages = max(4, max_messages)
        self.summarize_after = max(4, summarize_after)
        self.summarizer = summarizer
        self._summary = ""

    def apply(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        system = [m for m in messages if m.get("role") == "system"]
        rest = [m for m in messages if m.get("role") != "system"]
        if len(rest) <= self.max_messages:
            return messages
        cut = max(0, len(rest) - self.max_messages)
        old, keep = rest[:cut], rest[cut:]
        if self._summary or old:
            head_msgs = ([{"role": "assistant", "content": self._summary}]
                         if self._summary else [])
            if self.summarizer and old:
                text = "\n".join(str(m.get("content", ""))[:2000]
                                 for m in old + ([{"role": "assistant",
                                                  "content": self._summary}] if self._summary else []))
                try:
                    self._summary = self.summarizer(text)
                except Exception:
                    pass
            if not self._summary:
                self._summary = f"[{len(old)} earlier turns compressed]"
            return system + head_msgs + keep
        return system + rest[-self.max_messages:]
