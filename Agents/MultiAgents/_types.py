from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Union


class Status(Enum):
    PENDING = "pending"
    DISPATCHED = "dispatched"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


@dataclass
class UsageStats:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def add(self, other: "UsageStats" | dict[str, Any] | None) -> None:
        if other is None:
            return
        if isinstance(other, UsageStats):
            p, c, t = other.prompt_tokens, other.completion_tokens, other.total_tokens
        else:
            p = int(other.get("prompt_tokens", other.get("inputTokens", 0)) or 0)
            c = int(other.get("completion_tokens", other.get("outputTokens", 0)) or 0)
            t = int(other.get("total_tokens", other.get("totalTokens", p + c)) or 0)
        self.prompt_tokens += p
        self.completion_tokens += c
        self.total_tokens += t or (p + c)

    def to_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "UsageStats":
        if not data:
            return cls()
        p = int(data.get("prompt_tokens", data.get("inputTokens", 0)) or 0)
        c = int(data.get("completion_tokens", data.get("outputTokens", 0)) or 0)
        t = int(data.get("total_tokens", data.get("totalTokens", p + c)) or 0)
        return cls(prompt_tokens=p, completion_tokens=c, total_tokens=t)


@dataclass
class MetricsStats:
    latency_ms: int = 0

    def add(self, other: "MetricsStats" | dict[str, Any] | None) -> None:
        if other is None:
            return
        if isinstance(other, MetricsStats):
            self.latency_ms += other.latency_ms
        else:
            self.latency_ms += int(other.get("latency_ms", other.get("latencyMs", 0)) or 0)

    def to_dict(self) -> dict[str, int]:
        return {"latency_ms": self.latency_ms}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "MetricsStats":
        if not data:
            return cls()
        return cls(latency_ms=int(data.get("latency_ms", data.get("latencyMs", 0)) or 0))


@dataclass
class NodeResult:
    result: Union[str, Any, "MultiAgentResult", Exception]
    execution_time: float = 0.0
    status: Status = Status.PENDING
    accumulated_usage: UsageStats = field(default_factory=UsageStats)
    accumulated_metrics: MetricsStats = field(default_factory=MetricsStats)
    execution_count: int = 1
    interrupts: list[dict[str, Any]] = field(default_factory=list)

    def __str__(self) -> str:
        return self.text()

    def text(self) -> str:
        if isinstance(self.result, Exception):
            return f"Error: {self.result}"
        if isinstance(self.result, MultiAgentResult):
            return str(self.result).strip()
        if hasattr(self.result, "text"):
            return str(self.result.text or "").strip()
        return str(self.result).strip()

    def get_agent_results(self) -> list[Any]:
        if isinstance(self.result, Exception):
            return []
        if isinstance(self.result, MultiAgentResult):
            flattened: list[Any] = []
            for nested in self.result.results.values():
                flattened.extend(nested.get_agent_results())
            return flattened
        return [self.result]

    def to_dict(self) -> dict[str, Any]:
        if isinstance(self.result, Exception):
            payload: dict[str, Any] = {"type": "exception", "message": str(self.result)}
        elif isinstance(self.result, MultiAgentResult):
            payload = self.result.to_dict()
        elif hasattr(self.result, "text") and hasattr(self.result, "status"):
            payload = {
                "type": "agent_result",
                "status": self.result.status,
                "text": self.result.text,
                "steps": getattr(self.result, "steps", 0),
                "trace_summary": getattr(self.result, "trace_summary", {}),
            }
        else:
            payload = {"type": "text", "text": str(self.result)}
        return {
            "result": payload,
            "execution_time": self.execution_time,
            "status": self.status.value,
            "accumulated_usage": self.accumulated_usage.to_dict(),
            "accumulated_metrics": self.accumulated_metrics.to_dict(),
            "execution_count": self.execution_count,
            "interrupts": list(self.interrupts),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NodeResult":
        raw = data.get("result")
        if isinstance(raw, dict) and raw.get("type") == "multiagent_result":
            parsed: Any = MultiAgentResult.from_dict(raw)
        elif isinstance(raw, dict) and raw.get("type") == "exception":
            parsed = Exception(str(raw.get("message", "node failed")))
        elif isinstance(raw, dict) and raw.get("type") == "agent_result":
            from Agents.Agents.AgentResult import AgentResult
            parsed = AgentResult(
                status=str(raw.get("status", "done")),
                text=str(raw.get("text", "")),
                steps=int(raw.get("steps", 0)),
                trace_summary=dict(raw.get("trace_summary") or {}),
            )
        elif isinstance(raw, dict) and raw.get("type") == "text":
            parsed = str(raw.get("text", ""))
        else:
            parsed = str(raw or "")
        return cls(
            result=parsed,
            execution_time=float(data.get("execution_time", 0.0)),
            status=Status(data.get("status", "pending")),
            accumulated_usage=UsageStats.from_dict(data.get("accumulated_usage")),
            accumulated_metrics=MetricsStats.from_dict(data.get("accumulated_metrics")),
            execution_count=int(data.get("execution_count", 1)),
            interrupts=list(data.get("interrupts") or []),
        )


@dataclass
class MultiAgentResult:
    status: Status = Status.PENDING
    results: dict[str, NodeResult] = field(default_factory=dict)
    execution_time: float = 0.0
    node_history: list[str] = field(default_factory=list)
    orchestrator: str = ""
    accumulated_usage: UsageStats = field(default_factory=UsageStats)
    accumulated_metrics: MetricsStats = field(default_factory=MetricsStats)
    execution_count: int = 0
    interrupts: list[dict[str, Any]] = field(default_factory=list)

    def __str__(self) -> str:
        if self.interrupts:
            return str(self.interrupts)
        parts = []
        for node_id, node_result in self.results.items():
            text = node_result.text()
            if text:
                parts.append(f"{node_id}: {text}")
        return "\n".join(parts)

    def summary(self) -> str:
        completed = sum(1 for r in self.results.values() if r.status == Status.COMPLETED)
        failed = sum(1 for r in self.results.values() if r.status == Status.FAILED)
        return (
            f"[{self.orchestrator or 'multiagent'} {self.status.value} — "
            f"{completed} completed, {failed} failed, "
            f"{self.execution_time:.1f}s]"
        )

    def to_output(self) -> str:
        body = str(self).strip() or "(no output)"
        return f"{self.summary()}\n{body}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "multiagent_result",
            "orchestrator": self.orchestrator,
            "status": self.status.value,
            "results": {k: v.to_dict() for k, v in self.results.items()},
            "execution_time": self.execution_time,
            "node_history": list(self.node_history),
            "accumulated_usage": self.accumulated_usage.to_dict(),
            "accumulated_metrics": self.accumulated_metrics.to_dict(),
            "execution_count": self.execution_count,
            "interrupts": list(self.interrupts),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MultiAgentResult":
        return cls(
            status=Status(data.get("status", "pending")),
            results={k: NodeResult.from_dict(v) for k, v in (data.get("results") or {}).items()},
            execution_time=float(data.get("execution_time", 0.0)),
            node_history=list(data.get("node_history") or []),
            orchestrator=str(data.get("orchestrator", "")),
            accumulated_usage=UsageStats.from_dict(data.get("accumulated_usage")),
            accumulated_metrics=MetricsStats.from_dict(data.get("accumulated_metrics")),
            execution_count=int(data.get("execution_count", 0)),
            interrupts=list(data.get("interrupts") or []),
        )


def now() -> float:
    return time.time()
