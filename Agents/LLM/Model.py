from __future__ import annotations

import time
from contextvars import ContextVar, Token
from abc import ABC, abstractmethod
from contextlib import contextmanager
from typing import Any, Callable, Iterator

from Agents.Types.Messages import Message, ModelError, ModelResponse, Usage


_STREAM_CALLBACK: ContextVar[Callable[[str, str], None] | None] = ContextVar(
    "agent_model_stream_callback", default=None
)
_STREAM_SOURCE: ContextVar[str | None] = ContextVar("agent_model_stream_source", default=None)


@contextmanager
def model_stream_callback(
    callback: Callable[[str, str], None], *, source: str | None = None
) -> Iterator[None]:
    """Scope token streaming to one harness run, without mutating a shared model."""
    token: Token = _STREAM_CALLBACK.set(callback)
    source_token: Token = _STREAM_SOURCE.set(source)
    try:
        yield
    finally:
        _STREAM_SOURCE.reset(source_token)
        _STREAM_CALLBACK.reset(token)


def current_model_stream_callback() -> Callable[[str, str], None] | None:
    return _STREAM_CALLBACK.get()


def current_model_stream_source() -> str | None:
    return _STREAM_SOURCE.get()


class ModelProvider(ABC):
    name: str = "base"

    @abstractmethod
    def complete(self, messages: list[dict], tools: list[dict]) -> ModelResponse:
        pass

    def render(self, messages: list[dict], tools: list[dict]) -> str:
        parts = []
        for m in messages:
            role = m.get("role", "user")
            content = m.get("content") or ""
            parts.append(f"{role}: {content}")
        return "\n".join(parts)


class ModelRegistry:
    _providers: dict[str, type[ModelProvider]] = {}

    @classmethod
    def register(cls, kind: str, provider: type[ModelProvider]) -> None:
        cls._providers[kind] = provider

    @classmethod
    def create(cls, kind: str, **kwargs: Any) -> ModelProvider:
        if kind not in cls._providers:
            raise ModelError(f"unknown model provider {kind!r}; available: {', '.join(cls._providers)}")
        return cls._providers[kind](**kwargs)

    @classmethod
    def kinds(cls) -> list[str]:
        return list(cls._providers)


def with_retries(fn, max_retries: int = 4, base_delay: float = 1.0):
    attempt = 0
    while True:
        try:
            return fn()
        except ModelError as e:
            attempt += 1
            if not e.transient or attempt > max_retries:
                raise
            time.sleep(base_delay * (2 ** (attempt - 1)))
        except Exception as e:
            raise ModelError(str(e), transient=_is_transient(e)) from e


def _is_transient(e: Exception) -> bool:
    msg = str(e).lower()
    return any(k in msg for k in ("rate", "429", "503", "502", "timeout", "timed out", "overloaded", "connection"))
