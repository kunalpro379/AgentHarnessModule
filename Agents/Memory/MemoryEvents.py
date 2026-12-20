"""Per-user memory event bus: lets the UI re-render memory the moment something is remembered or learned."""
from __future__ import annotations

import queue
import threading
import time
from typing import Any, Dict, List


class MemoryEventBus:
    """In-process pub/sub. Subscribers get a bounded queue; a slow client drops its oldest events, never blocks writers."""

    def __init__(self, max_queue: int = 200) -> None:
        self._subs: Dict[str, List[queue.Queue]] = {}
        self._lock = threading.Lock()
        self._max = max_queue

    def subscribe(self, user_id: str) -> "queue.Queue[Dict[str, Any]]":
        q: queue.Queue = queue.Queue(maxsize=self._max)
        with self._lock:
            self._subs.setdefault(str(user_id), []).append(q)
        return q

    def unsubscribe(self, user_id: str, q: "queue.Queue") -> None:
        with self._lock:
            subs = self._subs.get(str(user_id), [])
            if q in subs:
                subs.remove(q)
            if not subs:
                self._subs.pop(str(user_id), None)

    def publish(self, user_id: str, event_type: str, **data: Any) -> int:
        event = {"type": event_type, "t": time.time(), **data}
        with self._lock:
            targets = list(self._subs.get(str(user_id), []))
        for q in targets:
            try:
                q.put_nowait(event)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(event)
                except Exception:
                    pass
        return len(targets)

    def subscriber_count(self, user_id: str) -> int:
        with self._lock:
            return len(self._subs.get(str(user_id), []))
