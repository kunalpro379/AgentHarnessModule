"""Tracing — OpenTelemetry-compatible spans over the agent run tree.

Span hierarchy mirrors execution:
  run → node → pattern.iteration → llm_call / tool_call / retrieval
Every span carries run_id, agent, node_id attributes for correlation.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator


class Span:
    """One unit of work. Wraps an OTel span when available, else no-op."""

    def __init__(self, name: str, **attributes: Any) -> None: ...

    def set_attribute(self, key: str, value: Any) -> None: ...
    def record_error(self, exc: BaseException) -> None: ...
    def add_event(self, name: str, attrs: dict | None = None) -> None: ...

    @asynccontextmanager
    async def child(self, name: str, **attributes: Any) -> AsyncIterator["Span"]:
        """Nested span."""
        ...
        yield self  # pragma: no cover


class Tracer:
    """Factory + sampler. Pluggable exporter (otlp, jaeger, console, none)."""

    def __init__(self, exporter: str = "console", sample_rate: float = 1.0) -> None: ...

    def start_span(self, name: str, **attributes: Any) -> Span: ...

    def span_for_event(self, event: Any) -> Span | None:
        """Bridge: AgentEvent → span attributes (used by EventBus subscriber)."""
        ...

    async def flush(self) -> None: ...
    async def shutdown(self) -> None: ...
