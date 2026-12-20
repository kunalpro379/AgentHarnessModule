from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from Agents.LLM.Model import ModelProvider, with_retries
from Agents.Types.Messages import ModelError, ModelResponse


class RoutingStrategy(Protocol):
    def pick(self, candidates: list[Any], attempts: list[dict],
             failed: Any | None = None) -> Any | None: ...


@dataclass
class _Attempt:
    candidate: Any
    error: str = ""
    at: float = field(default_factory=time.time)


class FallbackStrategy:
    """Ordered failover: skip candidates already tried since last success,
    prefer the one with fewest recorded failures, ties by declaration order."""

    def __init__(self, max_switches: int = 3) -> None:
        self.max_switches = max_switches
        self._failures: dict[int, int] = {}
        self._switches = 0

    def pick(self, candidates: list[Any], attempts: list[dict],
             failed: Any | None = None) -> Any | None:
        if self._switches >= self.max_switches:
            return None
        tried = {id(a.get("candidate")) for a in attempts}
        pool = [c for c in candidates if id(c) not in tried]
        if not pool:
            return None
        pool.sort(key=lambda c: (self._failures.get(id(c), 0),
                                 candidates.index(c)))
        return pool[0]

    def record_failure(self, candidate: Any) -> None:
        cid = id(candidate)
        self._failures[cid] = self._failures.get(cid, 0) + 1

    def record_success(self, candidate: Any) -> None:
        self._switches = 0
        self._failures.pop(id(candidate), None)

    def note_switch(self) -> None:
        self._switches += 1


class ClassifierStrategy:
    """Route by a cheap classifier callable: fn(task_hint) -> candidate index.

    Falls back to declaration order when the classifier declines.
    """

    def __init__(self, classifier) -> None:
        self.classifier = classifier

    def pick(self, candidates: list[Any], attempts: list[dict],
             failed: Any | None = None) -> Any | None:
        if not candidates:
            return None
        try:
            idx = int(self.classifier() or 0)
            idx = max(0, min(idx, len(candidates) - 1))
            return candidates[idx]
        except Exception:
            return candidates[0]


class ModelRouter(ModelProvider):
    """A ModelProvider that fails over across candidate providers.

    Candidates may be provider instances or (kind, kwargs) tuples resolved
    lazily through ModelRegistry.
    """

    name = "router"

    def __init__(self, candidates: list[Any],
                 strategy: RoutingStrategy | None = None,
                 model_id: str | None = None) -> None:
        self.candidates = list(candidates)
        self.strategy = strategy or FallbackStrategy()
        self.model_id = model_id
        self._resolved: list[ModelProvider] = []
        self._attempts: list[dict] = []
        self._current: ModelProvider | None = None

    def _resolve(self, cand: Any) -> ModelProvider:
        if isinstance(cand, ModelProvider):
            return cand
        if isinstance(cand, (list, tuple)) and cand:
            from Agents.LLM.Model import ModelRegistry
            return ModelRegistry.create(str(cand[0]), **(cand[1] if len(cand) > 1 else {}))
        raise ModelError(f"unusable routing candidate {cand!r}")

    @property
    def active(self) -> ModelProvider:
        if self._current is None:
            first = self._resolve(self.candidates[0])
            self._resolved.append(first)
            self._current = first
        return self._current

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelResponse:
        self._attempts = []
        idx = 0
        while idx < len(self.candidates):
            cand = self.candidates[idx]
            try:
                provider = self._resolve(cand)
            except Exception:
                idx += 1
                continue
            self._current = provider
            try:
                resp = with_retries(
                    lambda: provider.complete(messages, tools),
                    max_retries=getattr(provider, "max_retries", 2))
                if hasattr(self.strategy, "record_success"):
                    self.strategy.record_success(cand)
                return resp
            except ModelError as e:
                self._attempts.append({"candidate": cand, "error": str(e)})
                if hasattr(self.strategy, "record_failure"):
                    self.strategy.record_failure(cand)
                nxt = self.strategy.pick(self.candidates, self._attempts, e)
                if nxt is None or nxt is cand:
                    raise
                if hasattr(self.strategy, "note_switch"):
                    self.strategy.note_switch()
                idx = self.candidates.index(nxt)
                continue
        raise ModelError("all routing candidates exhausted")

    def render(self, messages: list[dict], tools: list[dict]) -> str:
        return self.active.render(messages, tools)
