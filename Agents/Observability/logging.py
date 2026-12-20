"""AgentLogger — structured logging bound to run/agent/node context.

Wraps stdlib logging / structlog; auto-injects run_id, agent, node_id,
trace_id so every line is correlatable.
"""
from __future__ import annotations

from typing import Any


class AgentLogger:
    def __init__(self, level: str = "INFO", fmt: str = "json") -> None: ...

    def for_context(self, **ctx: Any) -> "AgentLogger":
        """Return a child logger with bound context fields."""
        ...

    def debug(self, msg: str, **fields: Any) -> None: ...
    def info(self, msg: str, **fields: Any) -> None: ...
    def warning(self, msg: str, **fields: Any) -> None: ...
    def error(self, msg: str, exc: BaseException | None = None, **fields: Any) -> None: ...
