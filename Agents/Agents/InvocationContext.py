from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Limits:
    max_turns: int | None = None
    max_prompt_tokens: int | None = None
    max_completion_tokens: int | None = None
    max_total_tokens: int | None = None


@dataclass
class InvocationUsage:
    turns_taken: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class InvocationContext:
    """Handle to a request: shared limits + usage across nested/aux calls."""

    def __init__(self, limits: Limits | None = None,
                 parent: "InvocationContext | None" = None,
                 auxiliary: bool = False):
        self._limits = limits
        self._parent = parent
        self._auxiliary = auxiliary
        self._usage = InvocationUsage()
        self._structured_output_failures = 0

    @property
    def usage(self) -> InvocationUsage:
        return self._usage

    @property
    def limits(self) -> Limits | None:
        return self._limits

    @property
    def _limiting_parent(self) -> "InvocationContext | None":
        return None if self._auxiliary else self._parent

    def _record_usage(self, prompt_tokens: int, completion_tokens: int) -> None:
        with _USAGE_LOCK:
            ctx: InvocationContext | None = self
            while ctx is not None:
                ctx._usage.prompt_tokens += prompt_tokens
                ctx._usage.completion_tokens += completion_tokens
                ctx = ctx._parent

    def _reached_limit_reason(self) -> str | None:
        lim = self._limits
        if lim is None:
            return None
        u = self.usage
        if lim.max_turns is not None and u.turns_taken >= lim.max_turns:
            return "max_turns"
        if lim.max_prompt_tokens is not None and u.prompt_tokens >= lim.max_prompt_tokens:
            return "max_prompt_tokens"
        if lim.max_completion_tokens is not None and u.completion_tokens >= lim.max_completion_tokens:
            return "max_completion_tokens"
        if lim.max_total_tokens is not None and u.total_tokens >= lim.max_total_tokens:
            return "max_total_tokens"
        return None

    def take_turn(self) -> str | None:
        """Count one turn across self and limiting parents; stop reason or None."""
        with _USAGE_LOCK:
            ctx: InvocationContext | None = self
            while ctx is not None:
                if ctx._reached_limit_reason():
                    return ctx._reached_limit_reason()
                ctx = ctx._limiting_parent
            ctx = self
            while ctx is not None:
                ctx._usage.turns_taken += 1
                ctx = ctx._limiting_parent
            return None

    def nested(self, limits: Limits | None = None) -> "InvocationContext":
        return InvocationContext(limits=limits, parent=self)

    def auxiliary(self) -> "InvocationContext":
        return InvocationContext(parent=self, auxiliary=True)


_USAGE_LOCK = threading.Lock()


def create_invocation_context(limits: Limits | None = None,
                              parent: InvocationContext | None = None,
                              auxiliary: bool = False) -> InvocationContext:
    return InvocationContext(limits=limits, parent=parent, auxiliary=auxiliary)
