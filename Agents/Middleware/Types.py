from __future__ import annotations

from typing import Any, Protocol


class MiddlewareStage(Protocol):
    """A middleware object may implement input() and/or wrap().

    input(context) -> context | None   (transform before execution)
    wrap(context, nxt) -> result        (wrap the actual execution)
    """

    name: str


def is_middleware(obj: Any) -> bool:
    return hasattr(obj, "input") or hasattr(obj, "wrap")
