from __future__ import annotations

import time

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput

_MAX_SLEEP = 300.0


def sleep(ctx: ToolContext, seconds: float) -> ToolOutput:
    """Pause execution for a bounded duration (max 300s).

    Args:
        seconds: Number of seconds to pause (0-300).
    """
    try:
        secs = float(seconds)
    except (TypeError, ValueError):
        raise ToolError(f"seconds must be a number, got {seconds!r}")
    if secs < 0 or secs > _MAX_SLEEP:
        raise ToolError(f"seconds must be between 0 and {_MAX_SLEEP}")
    time.sleep(secs)
    return ToolOutput(f"Slept for {secs} seconds")


def stop(ctx: ToolContext, message: str = "") -> ToolOutput:
    """Gracefully end the agent loop after the current tool batch completes.

    Args:
        message: Optional final message describing why the loop is ending.
    """
    msg = (message or "").strip() or "Agent loop stopped."
    if len(msg) > 4096:
        raise ToolError("message exceeds 4096 characters")
    ctx.state.extra["stop_requested"] = True
    ctx.state.extra["stop_message"] = msg
    return ToolOutput(msg)


def register_utility_tools(registry) -> None:
    registry.register(sleep, name="sleep", risk=Risk.READ)
    registry.register(stop, name="stop", risk=Risk.READ)
