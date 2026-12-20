"""ToolExecutor — the guarded gateway every tool call passes through.

Decorator chain (see 03-design-patterns):
    policy check → arg validation → timeout → retry → circuit breaker →
    cache (optional) → audit event → call

Decorators are composable: RetryingToolExecutor, CachingToolExecutor,
GuardedToolExecutor wrap a base executor.
"""
from __future__ import annotations

from typing import Any, Protocol

from Agents.Tools.tool import ToolCall, ToolResult


class ToolPolicy(Protocol):
    """Decides whether a call is allowed (allowlist/denylist/ACL)."""

    def allow(self, call: ToolCall) -> bool: ...


class AllowAllPolicy:
    def allow(self, call: ToolCall) -> bool:
        return True


class AllowListPolicy:
    def __init__(self, allowed: set[str], denied: set[str] | None = None) -> None: ...
    def allow(self, call: ToolCall) -> bool: ...


class ToolExecutor:
    """Resolves ToolCall → ToolResult with all cross-cutting behavior."""

    def __init__(
        self,
        registry: Any,                     # ToolRegistry
        policy: ToolPolicy | None = None,
        timeout_s: float = 30.0,
        max_retries: int = 2,
        breaker_threshold: int = 5,
        cache: Any | None = None,
        bus: Any | None = None,            # EventBus for ToolCall/ToolResult events
    ) -> None: ...

    async def execute(self, call: ToolCall) -> ToolResult:
        """Full guarded pipeline. Never raises — errors become ToolResult."""
        ...

    async def execute_many(
        self, calls: list[ToolCall], parallel: bool = True
    ) -> list[ToolResult]:
        """Fan-out execution for parallel tool calls."""
        ...

    def spec_for_llm(self, allowed: list[str] | None = None) -> list[dict]:
        """Provider-ready function schemas filtered by policy."""
        ...


class CircuitBreaker:
    """Closed → Open (after threshold failures) → HalfOpen probe."""

    def __init__(self, threshold: int = 5, reset_after_s: float = 30.0) -> None: ...
    def allow(self) -> bool: ...
    def record_success(self) -> None: ...
    def record_failure(self) -> None: ...
    @property
    def state(self) -> str: ...   # closed | open | half_open
