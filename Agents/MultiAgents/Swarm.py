from __future__ import annotations

import copy
import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput

from .Base import MultiAgentBase
from ._child import build_child_harness, child_background_settings
from ._types import MetricsStats, MultiAgentResult, NodeResult, Status, UsageStats, now

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness

_HANDOFF_TOOL = "handoff_to_agent"
_CONTEXT_TOOL = "swarm_shared_context"


class SharedContext:
    def __init__(self, initial: dict[str, dict[str, Any]] | None = None) -> None:
        self.context: dict[str, dict[str, Any]] = copy.deepcopy(initial or {})

    def add_context(self, node_id: str, key: str, value: Any) -> None:
        if not isinstance(key, str) or not key.strip():
            raise ValueError("SharedContext key must be a non-empty string")
        try:
            json.dumps(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"SharedContext value for '{key}' must be JSON-serializable") from exc
        bucket = self.context.setdefault(node_id, {})
        bucket[key] = value

    def merge(self, node_id: str, values: dict[str, Any]) -> None:
        for k, v in (values or {}).items():
            self.add_context(node_id, str(k), v)

    def for_others(self, node_id: str) -> dict[str, dict[str, Any]]:
        return {k: v for k, v in self.context.items() if k != node_id}

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self.context)

    def restore(self, data: dict[str, dict[str, Any]]) -> None:
        self.context = copy.deepcopy(data)


@dataclass
class SwarmNode:
    node_id: str
    role: str = ""
    max_steps: int = 15
    harness: Any = None
    executor: Any = None
    result: NodeResult | None = None

    def reset_executor_state(self) -> None:
        harness = self.harness
        if harness is None:
            return
        harness.history.clear()
        harness.state.extra.clear()
        harness.state.plan = None
        harness._call_count = 0
        harness._call_seq = 0


@dataclass
class _InflightTurn:
    handoff_node: str
    handoff_message: str
    shared_context: dict[str, dict[str, Any]]
    outcome: Literal["open", "committed", "rolled_back"] = "open"


@dataclass
class SwarmResult(MultiAgentResult):
    orchestrator: str = "swarm"


@dataclass
class SwarmState:
    task: str = ""
    current_node: str = ""
    handoff_node: str = ""
    handoff_message: str = ""
    shared_context: SharedContext = field(default_factory=SharedContext)
    node_history: list[str] = field(default_factory=list)
    results: dict[str, NodeResult] = field(default_factory=dict)
    status: Status = Status.PENDING
    accumulated_usage: UsageStats = field(default_factory=UsageStats)
    accumulated_metrics: MetricsStats = field(default_factory=MetricsStats)
    execution_count: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


class Swarm(MultiAgentBase):
    def __init__(
        self,
        parent: "Harness",
        agents: list[dict[str, Any]],
        *,
        entry_point: str = "",
        max_handoffs: int = 20,
        max_iterations: int = 20,
        execution_timeout: float = 900.0,
        node_timeout: float = 300.0,
        repetitive_window: int = 6,
        repetitive_min_unique: int = 2,
        event_emitter: Any = None,
        id: str = "default_swarm",
    ) -> None:
        self.id = id
        self.parent = parent
        self.max_handoffs = max_handoffs
        self.max_iterations = max_iterations
        self.execution_timeout = execution_timeout
        self.node_timeout = node_timeout
        self.repetitive_window = repetitive_window
        self.repetitive_min_unique = repetitive_min_unique
        self._emit_event = event_emitter or getattr(getattr(parent, "config", None), "event_emitter", None)
        self.state = SwarmState()
        self.nodes: dict[str, SwarmNode] = {}
        self._pending_handoff: tuple[str, str, dict[str, Any]] | None = None
        self._recent_nodes: deque[str] = deque(maxlen=max(1, repetitive_window))
        self._build_nodes(agents, entry_point)

    def _emit(self, kind: str, **data: Any) -> None:
        payload = {"orchestrator": "swarm", "kind": kind, **data}
        if self.parent is not None:
            try:
                self.parent._emit("multiagent_event", payload)
            except Exception:
                pass
            return
        if not self._emit_event:
            return
        try:
            self._emit_event("multiagent_event", payload)
        except Exception:
            pass

    def _build_nodes(self, agents: list[dict[str, Any]], entry_point: str) -> None:
        from Agents.MultiAgents.Delegate import delegate_tools

        bg = child_background_settings(self.parent) if self.parent is not None else {
            "engine": None, "depth": 0, "max_depth": 3, "agent_max_steps": 40, "owner": None
        }
        seen: set[str] = set()
        for spec in agents:
            node_id = str(spec.get("name") or spec.get("id") or "").strip()
            if not node_id or node_id in seen:
                continue
            seen.add(node_id)
            role = str(spec.get("role") or spec.get("description") or "")
            max_steps = int(spec.get("max_steps") or 15)
            executor = spec.get("executor")
            node = SwarmNode(node_id=node_id, role=role, max_steps=max_steps, executor=executor)
            if executor is None and self.parent is not None:
                tools = delegate_tools(preset=str(spec.get("preset") or "minimal"), allow_edit=bool(spec.get("allow_edit", False)))
                tools.register(
                    lambda agent_name, message, context=None, _n=node_id: self._handoff(agent_name, message, context or {}, _n),
                    name=_HANDOFF_TOOL,
                    risk=Risk.READ,
                )
                tools.register(
                    lambda _n=node_id: self._shared_context_tool(_n),
                    name=_CONTEXT_TOOL,
                    risk=Risk.READ,
                )
                node.harness = build_child_harness(
                    self.parent,
                    tools=tools,
                    max_steps=max_steps,
                    background_engine=bg["engine"],
                    background_depth=bg["depth"],
                    background_max_depth=bg["max_depth"],
                    background_agent_max_steps=bg["agent_max_steps"],
                    background_owner=f"{bg['owner']}/swarm/{node_id}" if bg["owner"] else f"swarm/{node_id}",
                    extra_never=(_HANDOFF_TOOL, _CONTEXT_TOOL),
                    subagent_id=node_id,
                    subagent_role=role or node_id,
                )
            self.nodes[node_id] = node
        if not self.nodes:
            raise ValueError("swarm requires at least one named agent")
        entry = entry_point if entry_point in self.nodes else next(iter(self.nodes))
        self.state.current_node = entry

    def _handoff(self, agent_name: str, message: str, context: dict[str, Any], from_node: str) -> ToolOutput:
        if agent_name not in self.nodes:
            return ToolOutput(
                f"Unknown agent '{agent_name}'. Available: {', '.join(self.nodes)}",
                is_error=True,
            )
        with self.state.lock:
            self._pending_handoff = (agent_name, message, dict(context or {}))
            if context:
                self.state.shared_context.merge(from_node, context)
        return ToolOutput(f"Handing off to {agent_name}. Your turn ends here.")

    def _shared_context_tool(self, node_id: str) -> ToolOutput:
        others = self.state.shared_context.for_others(node_id)
        return ToolOutput(json.dumps(others, indent=2, default=str))

    def _roster_text(self) -> str:
        lines = []
        for node_id, node in self.nodes.items():
            desc = f" — {node.role}" if node.role else ""
            lines.append(f"- {node_id}{desc}")
        return "\n".join(lines)

    def _build_node_input(self, node: SwarmNode) -> str:
        parts = []
        if node.role:
            parts.append(f"Your role: {node.role}")
        if self.state.handoff_message:
            parts.append(f"Handoff message: {self.state.handoff_message}")
        parts.append(f"Original task: {self.state.task}")
        if self.state.node_history:
            parts.append("Agents that already worked on this: " + " -> ".join(self.state.node_history))
        context_items = []
        for nid, bucket in self.state.shared_context.context.items():
            for key, value in bucket.items():
                context_items.append(f"  - {nid}.{key}: {value}")
        if context_items:
            parts.append("Shared knowledge from previous agents:\n" + "\n".join(context_items))
        parts.append("Other agents you can hand off to:\n" + self._roster_text())
        parts.append(
            "Use handoff_to_agent to transfer control when another agent is better suited. "
            "Use swarm_shared_context to read what others wrote."
        )
        return "\n\n".join(parts)

    def _limits_exceeded(self, start: float, iteration: int) -> str:
        if len(self.state.node_history) >= self.max_handoffs:
            return f"max handoffs reached ({self.max_handoffs})"
        if iteration >= self.max_iterations:
            return f"max iterations reached ({self.max_iterations})"
        if time.time() - start > self.execution_timeout:
            return f"execution timeout ({self.execution_timeout}s)"
        return ""

    def _repetitive_handoff(self) -> bool:
        if self.repetitive_window <= 0 or len(self._recent_nodes) < self.repetitive_window:
            return False
        return len(set(self._recent_nodes)) < self.repetitive_min_unique

    def _run_node(self, node: SwarmNode, node_input: str) -> Any:
        if isinstance(node.executor, MultiAgentBase):
            return node.executor.run(node_input)
        if hasattr(node.executor, "send_message"):
            return node.executor.send_message(node_input)
        if callable(node.executor):
            return node.executor(node_input, self.state)
        harness = node.harness
        if harness is None:
            raise RuntimeError(f"swarm node '{node.node_id}' has no harness or executor")
        box: dict[str, Any] = {}
        from Agents.LLM.Model import current_model_stream_callback, model_stream_callback

        stream_callback = current_model_stream_callback()

        def work() -> None:
            try:
                if stream_callback is None:
                    box["result"] = harness.run(node_input)
                else:
                    # Plain threads don't inherit contextvars: re-scope the token stream
                    # so the node's reasoning/output is attributed to it in the UI.
                    with model_stream_callback(stream_callback, source=node.node_id):
                        box["result"] = harness.run(node_input)
            except Exception as error:
                box["error"] = error

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        thread.join(timeout=self.node_timeout)
        if thread.is_alive():
            raise TimeoutError(f"node '{node.node_id}' exceeded {self.node_timeout}s")
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def run(self, task: str, invocation_state: dict[str, Any] | None = None) -> SwarmResult:
        self.state.task = task
        self.state.status = Status.EXECUTING
        start = now()
        result = SwarmResult(status=Status.EXECUTING, orchestrator="swarm")
        iteration = 0
        current = self.state.current_node
        self._emit(
            "plan",
            nodes=[
                {
                    "id": nid,
                    "node_id": nid,
                    "name": node.role or nid,
                    "status": "pending",
                }
                for nid, node in self.nodes.items()
            ],
            entry_point=current,
        )
        try:
            while True:
                reason = self._limits_exceeded(start, iteration)
                if reason or self._repetitive_handoff():
                    self.state.status = Status.FAILED
                    result.status = Status.FAILED
                    break
                node = self.nodes.get(current)
                if node is None:
                    self.state.status = Status.FAILED
                    result.status = Status.FAILED
                    break
                iteration += 1
                self._recent_nodes.append(current)
                self._emit("node_start", node_id=current, name=node.role or current, status="executing")
                node.reset_executor_state()
                node_input = self._build_node_input(node)
                inflight = _InflightTurn(
                    handoff_node=self.state.handoff_node,
                    handoff_message=self.state.handoff_message,
                    shared_context=self.state.shared_context.snapshot(),
                )
                node_start = now()
                raw = None
                try:
                    raw = self._run_node(node, node_input)
                    if isinstance(raw, MultiAgentResult):
                        payload: Any = raw
                        status = raw.status
                        usage = raw.accumulated_usage
                        metrics = raw.accumulated_metrics
                        exec_count = raw.execution_count
                    elif hasattr(raw, "text") and hasattr(raw, "status"):
                        payload = raw
                        status = Status.COMPLETED if raw.status in ("done", "completed") else Status.FAILED
                        usage, metrics = self._usage_from_agent_result(raw, now() - node_start)
                        exec_count = 1
                    else:
                        payload = str(raw) if raw is not None else "(no output)"
                        status = Status.COMPLETED
                        usage = UsageStats()
                        metrics = MetricsStats(latency_ms=round((now() - node_start) * 1000))
                        exec_count = 1
                except Exception as error:
                    payload = error
                    status = Status.FAILED
                    usage = UsageStats()
                    metrics = MetricsStats(latency_ms=round((now() - node_start) * 1000))
                    exec_count = 1

                elapsed = now() - node_start
                node.result = NodeResult(
                    result=payload,
                    execution_time=elapsed,
                    status=status,
                    accumulated_usage=usage,
                    accumulated_metrics=metrics,
                    execution_count=exec_count,
                )
                self.state.results[current] = node.result
                self.state.node_history.append(current)
                self.state.execution_count += self._accumulate_result_stats(
                    self.state.accumulated_usage, self.state.accumulated_metrics, node.result
                )
                self._emit(
                    "node_stop",
                    node_id=current,
                    name=node.role or current,
                    status=status.value,
                    result_preview=node.result.text()[:300],
                    execution_time=round(elapsed, 2),
                )
                with self.state.lock:
                    pending = self._pending_handoff
                    self._pending_handoff = None
                if status == Status.FAILED:
                    self.state.handoff_node = inflight.handoff_node
                    self.state.handoff_message = inflight.handoff_message
                    self.state.shared_context.restore(inflight.shared_context)
                    inflight.outcome = "rolled_back"
                    self.state.status = Status.FAILED
                    result.status = Status.FAILED
                    break
                inflight.outcome = "committed"
                if pending:
                    target, message, _ = pending
                    self.state.handoff_node = target
                    self.state.handoff_message = message
                    self._emit("handoff", from_node=current, to_node=target, message=message[:300])
                    current = target
                    self.state.current_node = current
                    continue
                self.state.status = Status.COMPLETED
                result.status = Status.COMPLETED
                break
        except Exception as error:
            self.state.status = Status.FAILED
            result.status = Status.FAILED
            self._emit("error", message=str(error))

        result.results = dict(self.state.results)
        result.node_history = list(self.state.node_history)
        result.accumulated_usage = self.state.accumulated_usage
        result.accumulated_metrics = self.state.accumulated_metrics
        result.execution_count = self.state.execution_count
        result.execution_time = now() - start
        self._emit(
            "result",
            status=result.status.value,
            completed=sum(1 for r in result.results.values() if r.status == Status.COMPLETED),
            failed=sum(1 for r in result.results.values() if r.status == Status.FAILED),
            execution_time=round(result.execution_time, 2),
        )
        return result

    def serialize_state(self) -> dict[str, Any]:
        return {
            "type": "swarm",
            "id": self.id,
            "task": self.state.task,
            "current_node": self.state.current_node,
            "handoff_node": self.state.handoff_node,
            "handoff_message": self.state.handoff_message,
            "shared_context": self.state.shared_context.snapshot(),
            "node_history": list(self.state.node_history),
            "results": {k: v.to_dict() for k, v in self.state.results.items()},
            "status": self.state.status.value,
        }

    def deserialize_state(self, payload: dict[str, Any]) -> None:
        self.state.task = str(payload.get("task", ""))
        self.state.current_node = str(payload.get("current_node", ""))
        self.state.handoff_node = str(payload.get("handoff_node", ""))
        self.state.handoff_message = str(payload.get("handoff_message", ""))
        self.state.shared_context = SharedContext(payload.get("shared_context"))
        self.state.node_history = list(payload.get("node_history") or [])
        self.state.results = {
            k: NodeResult.from_dict(v) for k, v in (payload.get("results") or {}).items()
        }
        self.state.status = Status(payload.get("status", "pending"))
