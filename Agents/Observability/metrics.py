"""Metrics — counters/histograms/gauges for agents, tools, LLM, RAG.

Pluggable backends: prometheus, statsd, cloudwatch, in-memory (tests).
All metric names versioned: agentverse_llm_tokens_total etc.
"""
from __future__ import annotations

from typing import Any


class Metrics:
    def __init__(self, backend: str = "inmemory") -> None: ...

    # ---- counters ---------------------------------------------------------
    def incr(self, name: str, value: float = 1.0, **labels: Any) -> None: ...

    # ---- histograms ---------------------------------------------------------
    def observe(self, name: str, value: float, **labels: Any) -> None: ...

    # ---- gauges --------------------------------------------------------------
    def gauge(self, name: str, value: float, **labels: Any) -> None: ...

    # ---- domain helpers (kept here so callers don't scatter names) ------------
    def llm_call(self, model: str, tokens_in: int, tokens_out: int,
                 latency_ms: float, ok: bool) -> None: ...
    def tool_call(self, tool: str, latency_ms: float, ok: bool) -> None: ...
    def retrieval(self, store: str, latency_ms: float, hits: int) -> None: ...
    def agent_run(self, agent: str, pattern: str, latency_ms: float,
                  iterations: int, ok: bool) -> None: ...

    async def flush(self) -> None: ...
