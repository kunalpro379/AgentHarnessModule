"""Event bus — the Mediator/Observer backbone of the framework.

Every component emits AgentEvents; observability, audit, UI streaming and
workflow triggers subscribe. No component holds direct observer references.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable

from Agents.Core.state import NodeStatus


@dataclass
class AgentEvent:
    """Base event. `type` is the discriminator; payload in `data`."""

    type: str
    run_id: str
    agent: str | None = None
    node_id: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    ts: datetime = field(default_factory=datetime.utcnow)


# Convenience event constructors (kept as functions, not subclasses, so the
# stream stays a single serializable type):
#   run_started(), llm_request(), token(), tool_call(), tool_result(),
#   thought(), action(), observation(), state_transition(),
#   human_input_required(), run_completed(), run_failed()


EventHandler = Callable[[AgentEvent], Awaitable[None]]


class EventBus:
    """Async pub/sub. Handlers run as tasks; failures are logged, not raised."""

    def __init__(self) -> None:
        self._handlers: dict[str, list[EventHandler]] = {}
        self._wildcard: list[EventHandler] = []

    def subscribe(self, event_type: str | None, handler: EventHandler) -> None:
        """event_type=None subscribes to ALL events (wildcard)."""
        ...

    def unsubscribe(self, handler: EventHandler) -> None:
        ...

    async def publish(self, event: AgentEvent) -> None:
        """Dispatch to matching handlers concurrently."""
        ...

    async def collect(self) -> asyncio.Queue[AgentEvent]:
        """Return a queue subscribed to all events (for streaming APIs)."""
        ...
