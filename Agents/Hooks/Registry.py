from __future__ import annotations

import bisect
import inspect
import logging
from dataclasses import dataclass
from typing import Any, Callable, Protocol, runtime_checkable

from .Events import EVENT_TYPES, HookEvent

logger = logging.getLogger(__name__)


@runtime_checkable
class HookProvider(Protocol):
    def register_hooks(self, registry: "HookRegistry") -> None: ...


@dataclass
class _Entry:
    callback: Callable
    order: float
    seq: int


class HookRegistry:
    def __init__(self) -> None:
        self._callbacks: dict[str, list[_Entry]] = {}
        self._seq = 0

    def add_callback(self, event_type: str, callback: Callable,
                     order: int = 0) -> None:
        if event_type not in EVENT_TYPES and event_type != "*":
            logger.warning("unknown hook event type %r", event_type)
        self._seq += 1
        entries = self._callbacks.setdefault(event_type, [])
        entry = _Entry(callback, float(order), self._seq)
        keys = [e.order for e in entries]
        pos = bisect.bisect_right(keys, entry.order)
        # stable within same order by seq
        while pos < len(entries) and entries[pos].order == entry.order \
                and entries[pos].seq < entry.seq:
            pos += 1
        entries.insert(pos, entry)

    def register_provider(self, provider: HookProvider,
                          order: int = 0) -> None:
        provider.register_hooks(self)

    def dispatch(self, event: HookEvent | str, **kwargs: Any) -> HookEvent:
        if isinstance(event, str):
            cls = EVENT_TYPES.get(event)
            event = cls(**kwargs) if cls else HookEvent(type=event, **kwargs)
        for entry in list(self._callbacks.get(event.type, [])) + \
                list(self._callbacks.get("*", [])):
            try:
                result = entry.callback(event)
                if result is not None and hasattr(event, "__dict__"):
                    for k, v in (result.items() if isinstance(result, dict)
                                 else []):
                        setattr(event, k, v)
            except Exception:
                logger.exception("hook callback failed for %s", event.type)
        return event

    def on(self, event_type: str, order: int = 0):
        def deco(fn):
            self.add_callback(event_type, fn, order=order)
            return fn
        return deco
