from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable


class ConcurrentInvocationError(RuntimeError):
    pass


class InvocationGuard:
    """Per-agent mutual exclusion for synchronous invocations."""

    def __init__(self, mode: str = "reject"):
        if mode not in ("reject", "queue"):
            raise ValueError("mode must be 'reject' or 'queue'")
        self.mode = mode
        self._lock = threading.Lock()

    def run(self, fn: Callable[[], Any]) -> Any:
        if self.mode == "reject":
            if not self._lock.acquire(blocking=False):
                raise ConcurrentInvocationError(
                    "agent is already processing an invocation")
            try:
                return fn()
            finally:
                self._lock.release()
        with self._lock:
            return fn()


@dataclass
class _Inflight:
    event: threading.Event = field(default_factory=threading.Event)
    result: Any = None
    error: BaseException | None = None


class IdempotencyRegistry:
    """Deduplicate retried invocations via caller-supplied tokens."""

    def __init__(self, ttl_seconds: float = 300.0):
        self.ttl_seconds = ttl_seconds
        self._inflight: dict[str, _Inflight] = {}
        self._results: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def _gc(self) -> None:
        now = time.time()
        for k in [k for k, (ts, _) in self._results.items() if now - ts > self.ttl_seconds]:
            self._results.pop(k, None)

    def lookup(self, token: str) -> tuple[bool, Any]:
        """Returns (completed, result)."""
        with self._lock:
            self._gc()
            if token in self._results:
                return True, self._results[token][1]
            return False, None

    def run(self, token: str, fn: Callable[[], Any]) -> Any:
        with self._lock:
            self._gc()
            if token in self._results:
                return self._results[token][1]
            inflight = self._inflight.get(token)
            if inflight is None:
                inflight = _Inflight()
                self._inflight[token] = inflight
                owner = True
            else:
                owner = False
        if not owner:
            inflight.event.wait(timeout=self.ttl_seconds)
            if inflight.error:
                raise inflight.error
            return inflight.result
        try:
            result = fn()
            inflight.result = result
            with self._lock:
                self._results[token] = (time.time(), result)
            return result
        except BaseException as exc:
            inflight.error = exc
            raise
        finally:
            inflight.event.set()
            with self._lock:
                self._inflight.pop(token, None)


def new_token() -> str:
    return uuid.uuid4().hex
