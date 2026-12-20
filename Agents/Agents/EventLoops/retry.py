from __future__ import annotations

import logging
import time
from typing import Any, Callable

from Agents.Agents.EventLoops.events import ThrottleEvent

logger = logging.getLogger(__name__)


class ModelRetryStrategy:
    """Exponential-backoff retry for transient model failures (sync port)."""

    def __init__(self, max_attempts: int = 6, initial_delay: float = 1.0,
                 max_delay: float = 60.0, sleeper: Callable[[float], None] | None = None):
        self.max_attempts = max(1, max_attempts)
        self.initial_delay = initial_delay
        self.max_delay = max_delay
        self._sleeper = sleeper or time.sleep
        self._attempt = 0

    def is_retryable(self, exc: Exception) -> bool:
        if getattr(exc, "transient", False):
            return True
        msg = str(exc).lower()
        return any(k in msg for k in
                   ("rate", "429", "503", "502", "timeout", "timed out",
                    "overloaded", "connection", "throttl"))

    def delay_for(self, attempt: int) -> float:
        return min(self.initial_delay * (2 ** attempt), self.max_delay)

    def reset(self) -> None:
        self._attempt = 0

    def run(self, fn: Callable[[], Any],
            on_throttle: Callable[[ThrottleEvent], None] | None = None) -> Any:
        """Call fn() retrying transient errors; returns fn result or raises."""
        while True:
            try:
                result = fn()
                self.reset()
                return result
            except Exception as exc:
                if not self.is_retryable(exc):
                    raise
                self._attempt += 1
                if self._attempt >= self.max_attempts:
                    raise
                delay = self.delay_for(self._attempt - 1)
                logger.debug("model retry attempt=%d delay=%.1fs err=%s",
                             self._attempt, delay, exc)
                if on_throttle:
                    on_throttle(ThrottleEvent(delay=delay))
                self._sleeper(delay)
