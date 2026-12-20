from __future__ import annotations

import logging
from typing import Any, Callable

from Agents.Agents.Experimental.steering.action import (
    Guide,
    Interrupt,
    ModelSteeringAction,
    Proceed,
    ToolSteeringAction,
)
from Agents.Agents.Experimental.steering.context import (
    SteeringContext,
    SteeringContextProvider,
)

logger = logging.getLogger(__name__)


class SteeringHandler:
    """Base steering handler: just-in-time guidance instead of prompt stuffing."""

    name = "steering"

    def __init__(self, context_providers: list[SteeringContextProvider] | None = None):
        self.steering_context = SteeringContext()
        self._providers = context_providers or []
        self._callbacks: dict[str, list[Callable]] = {}
        for provider in self._providers:
            for kind, cb in provider.context_callbacks().items():
                self._callbacks.setdefault(kind, []).append(cb)

    def on_event(self, kind: str, event: Any) -> None:
        for cb in self._callbacks.get(kind, []):
            try:
                cb(event, self.steering_context)
            except Exception as exc:
                logger.debug("steering context callback failed: %s", exc)

    def steer_before_tool(self, tool_use: dict[str, Any],
                          **kwargs: Any) -> ToolSteeringAction:
        return Proceed(reason="default: allow tool execution")

    def steer_after_model(self, message: str, stop_reason: str = "",
                          **kwargs: Any) -> ModelSteeringAction:
        return Proceed(reason="default: accept model response")

    def apply_tool_action(self, action: ToolSteeringAction) -> dict[str, Any]:
        if isinstance(action, Proceed):
            return {"proceed": True}
        if isinstance(action, Guide):
            return {"cancel": True,
                    "reason": f"Tool call cancelled. {action.reason} "
                              "You MUST follow this guidance immediately."}
        if isinstance(action, Interrupt):
            return {"interrupt": True, "reason": action.reason}
        return {"proceed": True}

    def apply_model_action(self, action: ModelSteeringAction) -> dict[str, Any]:
        if isinstance(action, Proceed):
            return {"proceed": True}
        if isinstance(action, Guide):
            return {"retry": True, "guidance": action.reason}
        return {"proceed": True}
