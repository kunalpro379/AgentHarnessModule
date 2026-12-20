from __future__ import annotations

from typing import Any

from Agents.ContextMgmt.Offload import (
    BaseOffloadStrategy,
    ContextState,
    EmergencyTruncateStrategy,
    Offload,
    total_tokens,
)

STRATEGY_PRESET_NAMES: tuple[str, ...] = (
    "proactive_summarization",
    "large_tool_offloading",
    "overflow_protection",
    "stale_tool_cleanup",
)

CONTEXT_MANAGER_PRESETS: tuple[str, ...] = ("auto", "agentic")


def _resolve_preset(name: str) -> list[BaseOffloadStrategy]:
    if name == "proactive_summarization":
        return [Offload.summarize("*").when(context_utilization="70%",
                                             preserve_recent="70%")]
    if name == "large_tool_offloading":
        return [Offload.truncate("tool_results",
                                 {"preview_tokens": 1000})
                .when(block_threshold=2500)]
    if name == "overflow_protection":
        return [Offload.drop("*").when(context_utilization="100%",
                                       preserve_recent=4)]
    if name == "stale_tool_cleanup":
        return [Offload.drop("tool_results").when(preserve_recent=5)]
    raise ValueError(
        f'Unknown strategy preset: "{name}". Valid: {", ".join(STRATEGY_PRESET_NAMES)}')


def resolve_strategies(entries: list[Any]) -> list[BaseOffloadStrategy]:
    out: list[BaseOffloadStrategy] = []
    for entry in entries:
        if isinstance(entry, str):
            out.extend(_resolve_preset(entry))
        elif callable(getattr(entry, "apply", None)):
            out.append(entry)
        else:
            raise ValueError(f"strategy entries must be a strategy or preset name, got {entry!r}")
    return out


class ContextManager:
    """Strategy pipeline for context reduction; emergency truncate always last."""

    def __init__(self, *, strategies: list[Any] | None = None,
                 stash: Any = None,
                 budget_tokens: int = 12000,
                 summarizer: Any = None):
        if strategies is not None:
            user = resolve_strategies(strategies)
        elif stash is not None or True:
            user = [
                Offload.truncate("tool_results", {"preview_tokens": 750})
                .when(block_threshold=1500),
                Offload.summarize("*").when(context_utilization="85%",
                                             preserve_recent=4),
            ]
        else:
            user = []
        self._strategies: list[BaseOffloadStrategy] = [
            *user, EmergencyTruncateStrategy()]
        self.stash = stash
        self.budget_tokens = budget_tokens
        self.summarizer = summarizer

    @staticmethod
    def from_strategy(strategy: Any) -> "ContextManager | None":
        if strategy in (False, None):
            return None
        if isinstance(strategy, ContextManager):
            return strategy
        if isinstance(strategy, str):
            if strategy == "auto":
                return ContextManager()
            if strategy == "agentic":
                return ContextManager(strategies=[
                    Offload.truncate("tool_results", {"preview_tokens": 750})
                    .when(block_threshold=8000),
                    Offload.summarize("*").when(preserve_recent=4),
                ])
            raise ValueError(f"unknown context_manager preset: {strategy!r}")
        if isinstance(strategy, dict):
            return ContextManager(strategies=strategy.get("strategies"),
                                  budget_tokens=int(strategy.get("budget_tokens", 12000)))
        raise ValueError(f"invalid context_manager value: {strategy!r}")

    def utilization(self, messages: list[dict[str, Any]]) -> float:
        return total_tokens(messages) / max(1, self.budget_tokens)

    def reduce(self, messages: list[dict[str, Any]],
               overflow: bool = False,
               stash: Any = None) -> tuple[list[dict[str, Any]], list[str]]:
        state = ContextState(
            messages=list(messages),
            utilization=self.utilization(messages),
            overflow=overflow,
            stash=stash if stash is not None else self.stash,
            metadata={"summarizer": self.summarizer} if self.summarizer else {},
        )
        applied: list[str] = []
        for strategy in self._strategies:
            try:
                if isinstance(strategy, EmergencyTruncateStrategy) and applied:
                    state.overflow = False
                if strategy.apply(state):
                    applied.append(strategy.name)
                    state.utilization = self.utilization(state.messages)
            except Exception:
                continue
        return state.messages, applied
