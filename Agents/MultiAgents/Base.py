from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

from ._types import MetricsStats, MultiAgentResult, NodeResult, UsageStats


class MultiAgentBase(ABC):
    id: str = "multiagent"

    @abstractmethod
    def run(self, task: str, invocation_state: dict[str, Any] | None = None) -> MultiAgentResult:
        raise NotImplementedError

    async def invoke_async(
        self, task: str, invocation_state: dict[str, Any] | None = None
    ) -> MultiAgentResult:
        return await asyncio.to_thread(self.run, task, invocation_state)

    async def stream_async(
        self, task: str, invocation_state: dict[str, Any] | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        result = await self.invoke_async(task, invocation_state)
        yield {"result": result}

    def __call__(
        self, task: str, invocation_state: dict[str, Any] | None = None
    ) -> MultiAgentResult:
        return self.run(task, invocation_state)

    def serialize_state(self) -> dict[str, Any]:
        raise NotImplementedError

    def deserialize_state(self, payload: dict[str, Any]) -> None:
        raise NotImplementedError

    def _usage_from_agent_result(self, raw: Any, elapsed_s: float) -> tuple[UsageStats, MetricsStats]:
        usage = UsageStats()
        metrics = MetricsStats(latency_ms=round(elapsed_s * 1000))
        trace = getattr(raw, "trace_summary", None)
        if isinstance(trace, dict):
            usage.add(trace)
            lat = trace.get("model_latency_s")
            if isinstance(lat, (int, float)) and lat > 0:
                metrics.latency_ms = max(metrics.latency_ms, round(lat * 1000))
        return usage, metrics

    def _accumulate_result_stats(
        self, target_usage: UsageStats, target_metrics: MetricsStats, node_result: NodeResult
    ) -> int:
        target_usage.add(node_result.accumulated_usage)
        target_metrics.add(node_result.accumulated_metrics)
        return node_result.execution_count
