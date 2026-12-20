from __future__ import annotations

from typing import Any


class MiddlewareRegistry:
    def __init__(self, middlewares: list | None = None) -> None:
        self._middlewares = [m for m in (middlewares or [])
                             if hasattr(m, "input") or hasattr(m, "wrap")]

    def register(self, middleware: Any) -> None:
        self._middlewares.append(middleware)

    @property
    def middlewares(self) -> list:
        return list(self._middlewares)

    def apply_input(self, stage: str, context: Any) -> Any:
        for mw in self._middlewares:
            fn = getattr(mw, "input", None)
            if fn is None:
                continue
            try:
                result = fn(stage, context)
                if result is not None:
                    context = result
            except Exception:
                continue
        return context

    def wrap(self, stage: str, context: Any, nxt) -> Any:
        def call(idx: int, ctx):
            if idx >= len(self._middlewares):
                return nxt(ctx)
            mw = self._middlewares[idx]
            fn = getattr(mw, "wrap", None)
            if fn is None:
                return call(idx + 1, ctx)
            return fn(stage, ctx, lambda c: call(idx + 1, c))

        return call(0, context)


def from_config(value: Any) -> "MiddlewareRegistry":
    if value is None:
        return MiddlewareRegistry()
    if isinstance(value, MiddlewareRegistry):
        return value
    if isinstance(value, (list, tuple)):
        return MiddlewareRegistry(list(value))
    return MiddlewareRegistry([value])
