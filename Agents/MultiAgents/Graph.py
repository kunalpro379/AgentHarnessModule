from __future__ import annotations

import inspect
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .Base import MultiAgentBase
from ._child import build_child_harness, child_background_settings
from ._types import MetricsStats, MultiAgentResult, NodeResult, Status, UsageStats, now

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness


def _accepts_invocation_state(fn: Any) -> bool:
    try:
        return "invocation_state" in inspect.signature(fn).parameters
    except (ValueError, TypeError):
        return False


@dataclass
class GraphNode:
    node_id: str
    executor: Any = None
    role: str = ""
    max_steps: int = 15
    spec: dict[str, Any] = field(default_factory=dict)
    harness: Any = None
    result: NodeResult | None = None
    execution_status: Status = Status.PENDING

    def reset_executor_state(self) -> None:
        if self.harness is not None:
            self.harness.history.clear()
            self.harness.state.extra.clear()
            self.harness.state.plan = None
            self.harness._call_count = 0
            self.harness._call_seq = 0
        self.execution_status = Status.PENDING
        self.result = None


@dataclass
class GraphEdge:
    from_node: str
    to_node: str
    condition: Any = None

    def should_traverse(self, state: "GraphState", *, invocation_state: dict[str, Any]) -> bool:
        condition = self.condition
        if condition is None:
            return True
        if callable(condition):
            try:
                if _accepts_invocation_state(condition):
                    return bool(condition(state, invocation_state=invocation_state))
                return bool(condition(state))
            except Exception:
                return False
        if isinstance(condition, str):
            res = state.results.get(self.from_node)
            text = res.text().lower() if res else ""
            if condition == "always":
                return True
            if condition.startswith("contains:"):
                return condition.split(":", 1)[1].lower() in text
            if condition.startswith("not_contains:"):
                return condition.split(":", 1)[1].lower() not in text
            return True
        return True


class GraphState:
    def __init__(self, task: str = "") -> None:
        self.task = task
        self.status = Status.PENDING
        self.completed_nodes: set[str] = set()
        self.failed_nodes: set[str] = set()
        self.results: dict[str, NodeResult] = {}
        self.execution_order: list[str] = []
        self.accumulated_usage = UsageStats()
        self.accumulated_metrics = MetricsStats()
        self.execution_count = 0
        self.start_time = now()


@dataclass
class GraphResult(MultiAgentResult):
    orchestrator: str = "graph"
    total_nodes: int = 0
    completed_nodes: int = 0
    failed_nodes: int = 0
    execution_order: list[str] = field(default_factory=list)


class GraphBuilder:
    def __init__(self, id: str = "default_graph") -> None:
        self.id = id
        self.nodes: dict[str, GraphNode] = {}
        self.edges: list[GraphEdge] = []
        self.entry_points: set[str] = set()
        self.max_node_executions: int | None = None
        self.execution_timeout: float | None = None
        self.node_timeout: float = 300.0
        self.max_workers: int = 4
        self.reset_on_revisit: bool = False

    def add_node(
        self,
        node_id: str,
        spec: dict[str, Any] | None = None,
        executor: Any = None,
        role: str = "",
        max_steps: int = 15,
    ) -> GraphNode:
        if node_id in self.nodes:
            raise ValueError(f"node '{node_id}' already exists")
        node = GraphNode(
            node_id=node_id,
            executor=executor,
            role=role or (spec or {}).get("role", ""),
            max_steps=int((spec or {}).get("max_steps") or max_steps),
            spec=dict(spec or {}),
        )
        self.nodes[node_id] = node
        return node

    def add_edge(self, from_node: str, to_node: str, condition: Any = None) -> GraphEdge:
        if from_node not in self.nodes or to_node not in self.nodes:
            raise ValueError("edge endpoints must reference existing nodes")
        edge = GraphEdge(from_node=from_node, to_node=to_node, condition=condition)
        self.edges.append(edge)
        return edge

    def set_entry_point(self, node_id: str) -> "GraphBuilder":
        if node_id not in self.nodes:
            raise ValueError(f"node '{node_id}' not found")
        self.entry_points.add(node_id)
        return self

    def set_max_node_executions(self, n: int) -> "GraphBuilder":
        self.max_node_executions = n
        return self

    def set_execution_timeout(self, seconds: float) -> "GraphBuilder":
        self.execution_timeout = seconds
        return self

    def set_node_timeout(self, seconds: float) -> "GraphBuilder":
        self.node_timeout = seconds
        return self

    def set_max_workers(self, n: int) -> "GraphBuilder":
        self.max_workers = max(1, int(n))
        return self

    def reset_on_revisit_enabled(self, enabled: bool = True) -> "GraphBuilder":
        self.reset_on_revisit = enabled
        return self

    def build(self, event_emitter: Any = None,
              parent: Any = None) -> "Graph":
        if not self.nodes:
            raise ValueError("graph must contain at least one node")
        if not self.entry_points:
            depended = {e.to_node for e in self.edges}
            self.entry_points = {n for n in self.nodes if n not in depended}
            if not self.entry_points:
                raise ValueError("no entry points found")
        return Graph(self, parent=parent, event_emitter=event_emitter)


class Graph(MultiAgentBase):
    def __init__(
        self,
        builder: GraphBuilder,
        parent: "Harness" | None = None,
        event_emitter: Any = None,
    ) -> None:
        self.id = builder.id
        self.builder = builder
        self.parent = parent
        self.state = GraphState()
        self._emit_event = event_emitter
        self._lock = threading.Lock()
        self._node_harnesses: dict[str, Any] = {}
        self._invocation_state: dict[str, Any] = {}
        if parent is not None:
            self._prepare_nodes()

    def _emit(self, kind: str, **data: Any) -> None:
        payload = {"orchestrator": "graph", "kind": kind, **data}
        if self.parent is not None:
            try:
                self.parent._emit("multiagent_event", payload)
            except Exception:
                pass
            return
        emitter = self._emit_event
        if not emitter:
            return
        try:
            emitter("multiagent_event", payload)
        except Exception:
            pass

    def _prepare_nodes(self) -> None:
        from Agents.MultiAgents.Delegate import delegate_tools

        bg = child_background_settings(self.parent)
        for node_id, node in self.builder.nodes.items():
            if node.executor is not None:
                continue
            allow_edit = bool(node.spec.get("allow_edit", False))
            preset = str(node.spec.get("preset") or "minimal")
            tools = delegate_tools(preset=preset, allow_edit=allow_edit)
            node.harness = build_child_harness(
                self.parent,
                tools=tools,
                max_steps=node.max_steps,
                background_engine=bg["engine"],
                background_depth=bg["depth"],
                background_max_depth=bg["max_depth"],
                background_agent_max_steps=bg["agent_max_steps"],
                background_owner=f"{bg['owner']}/graph/{node_id}" if bg["owner"] else f"graph/{node_id}",
                subagent_id=node_id,
                subagent_role=node.role or node_id,
            )
            self._node_harnesses[node_id] = node.harness

    def _is_ready(self, node_id: str, batch: set[str]) -> bool:
        node = self.builder.nodes.get(node_id)
        incoming = [e for e in self.builder.edges if e.to_node == node_id]
        if node is not None and node.spec.get("join") and incoming:
            # fan-in join: wait until EVERY upstream node has finished
            # (completed or failed), then consume whichever outputs pass
            # their edge conditions.
            done = (self.state.completed_nodes | self.state.failed_nodes)
            if not all(e.from_node in done for e in incoming):
                return False
            return any(
                e.from_node in self.state.completed_nodes
                and e.should_traverse(
                    self.state, invocation_state=self._invocation_state)
                for e in incoming)
        for edge in self.builder.edges:
            if edge.to_node == node_id and edge.from_node in batch:
                if edge.should_traverse(self.state, invocation_state=self._invocation_state):
                    return True
        return False

    def _find_ready(self, completed_batch: set[str]) -> list[str]:
        valid_batch = {n for n in completed_batch if n not in self.state.failed_nodes}
        if not valid_batch:
            return []
        candidates = {e.to_node for e in self.builder.edges if e.from_node in valid_batch}
        ready = []
        for node_id in candidates:
            if node_id in self.state.failed_nodes:
                continue
            if node_id in self.state.completed_nodes and not self.builder.reset_on_revisit:
                continue
            if self._is_ready(node_id, valid_batch):
                ready.append(node_id)
        if not ready:
            remaining = [
                n for n in self.builder.nodes
                if n not in self.state.completed_nodes and n not in self.state.failed_nodes
            ]
            frontier = [n for n in remaining if not any(e.to_node == n for e in self.builder.edges)]
            ready = [n for n in frontier if n in self.builder.entry_points]
        return ready

    def _build_node_input(self, node_id: str) -> str:
        node = self.builder.nodes[node_id]
        parts = []
        if node.role:
            parts.append(f"Your role: {node.role}")
        parts.append(f"Original task: {self.state.task}")
        inputs = []
        for edge in self.builder.edges:
            if edge.to_node != node_id:
                continue
            src = self.state.results.get(edge.from_node)
            if src is None or src.status == Status.FAILED:
                continue
            if not edge.should_traverse(self.state, invocation_state=self._invocation_state):
                continue
            agent_results = src.get_agent_results()
            if len(agent_results) > 1:
                lines = [f"From {edge.from_node}:"]
                for item in agent_results:
                    item_text = str(getattr(item, "text", item) or "").strip()
                    if item_text:
                        lines.append(f"  - {item_text}")
                inputs.append("\n".join(lines))
            else:
                inputs.append(f"From {edge.from_node}:\n{src.text()}")
        if inputs:
            parts.append("Inputs from previous nodes:\n\n" + "\n\n".join(inputs))
        spec_task = node.spec.get("task")
        if spec_task:
            parts.append(f"Node instruction: {spec_task}")
        return "\n\n".join(parts)

    def _should_continue(self) -> tuple[bool, str]:
        if (
            self.builder.max_node_executions is not None
            and len(self.state.execution_order) >= self.builder.max_node_executions
        ):
            return False, "max node executions reached"
        if self.builder.execution_timeout is not None:
            if now() - self.state.start_time > self.builder.execution_timeout:
                return False, "execution timeout"
        return True, ""

    def _execute_node(self, node_id: str) -> NodeResult:
        node = self.builder.nodes[node_id]
        if self.builder.reset_on_revisit and node_id in self.state.completed_nodes:
            node.reset_executor_state()
            with self._lock:
                self.state.completed_nodes.discard(node_id)
        node.execution_status = Status.EXECUTING
        self._emit("node_start", node_id=node_id, name=node.role or node_id, status="executing")
        node_input = self._build_node_input(node_id)
        start = now()
        try:
            if isinstance(node.executor, MultiAgentBase):
                raw = node.executor.run(node_input, self._invocation_state)
            elif hasattr(node.executor, "send_message"):
                raw = node.executor.send_message(node_input)
            elif callable(node.executor):
                raw = node.executor(node_input, self.state)
            else:
                harness = node.harness
                if harness is None:
                    raise RuntimeError(f"node '{node_id}' has no executor")
                node.reset_executor_state()
                raw = self._run_with_timeout(harness, node_input)
            elapsed = now() - start
            if isinstance(raw, MultiAgentResult):
                result = NodeResult(
                    result=raw,
                    execution_time=elapsed,
                    status=raw.status,
                    accumulated_usage=raw.accumulated_usage,
                    accumulated_metrics=raw.accumulated_metrics,
                    execution_count=raw.execution_count,
                )
            elif hasattr(raw, "text") and hasattr(raw, "status"):
                status = Status.COMPLETED if raw.status in ("done", "completed") else Status.FAILED
                usage, metrics = self._usage_from_agent_result(raw, elapsed)
                result = NodeResult(
                    result=raw,
                    execution_time=elapsed,
                    status=status,
                    accumulated_usage=usage,
                    accumulated_metrics=metrics,
                    execution_count=1,
                )
            else:
                result = NodeResult(
                    result=str(raw),
                    execution_time=elapsed,
                    status=Status.COMPLETED,
                    accumulated_metrics=MetricsStats(latency_ms=round(elapsed * 1000)),
                    execution_count=1,
                )
        except Exception as error:
            elapsed = now() - start
            result = NodeResult(
                result=error,
                execution_time=elapsed,
                status=Status.FAILED,
                accumulated_metrics=MetricsStats(latency_ms=round(elapsed * 1000)),
                execution_count=1,
            )
        node.execution_status = result.status
        node.result = result
        preview = result.text()[:300]
        self._emit(
            "node_stop",
            node_id=node_id,
            name=node.role or node_id,
            status=result.status.value,
            result_preview=preview,
            execution_time=round(result.execution_time, 2),
        )
        return result

    def _run_with_timeout(self, harness: Any, node_input: str) -> Any:
        box: dict[str, Any] = {}

        def work() -> None:
            try:
                box["result"] = harness.run(node_input)
            except Exception as error:
                box["error"] = error

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        thread.join(timeout=self.builder.node_timeout)
        if thread.is_alive():
            raise TimeoutError(f"node exceeded {self.builder.node_timeout}s")
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def run(self, task: str, invocation_state: dict[str, Any] | None = None) -> GraphResult:
        self._invocation_state = dict(invocation_state or {})
        self.state = GraphState(task=task)
        self.state.status = Status.EXECUTING
        start = now()
        result = GraphResult(
            status=Status.EXECUTING,
            orchestrator="graph",
            total_nodes=len(self.builder.nodes),
        )
        ready = list(self.builder.entry_points)
        self._emit(
            "plan",
            nodes=[
                {
                    "id": nid,
                    "node_id": nid,
                    "name": node.role or nid,
                    "status": "pending",
                }
                for nid, node in self.builder.nodes.items()
            ],
            edges=[
                {
                    "from": e.from_node,
                    "to": e.to_node,
                    "condition": str(e.condition or ""),
                }
                for e in self.builder.edges
            ],
            entry_points=sorted(self.builder.entry_points),
        )
        try:
            while ready:
                ok, _ = self._should_continue()
                if not ok:
                    self.state.status = Status.FAILED
                    result.status = Status.FAILED
                    break
                if self.builder.reset_on_revisit:
                    batch = [n for n in ready if n not in self.state.failed_nodes]
                else:
                    batch = [
                        n for n in ready
                        if n not in self.state.completed_nodes and n not in self.state.failed_nodes
                    ]
                ready = []
                if not batch:
                    break
                for nid in batch:
                    self.builder.nodes[nid].execution_status = Status.DISPATCHED
                workers = min(len(batch), self.builder.max_workers)
                outcomes: dict[str, NodeResult] = {}
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = {pool.submit(self._execute_node, n): n for n in batch}
                    for future in as_completed(futures):
                        node_id = futures[future]
                        try:
                            outcomes[node_id] = future.result()
                        except Exception as error:
                            outcomes[node_id] = NodeResult(
                                result=error, status=Status.FAILED, execution_time=0.0
                            )
                completed_batch: set[str] = set()
                for node_id, node_result in outcomes.items():
                    self.state.results[node_id] = node_result
                    self.state.execution_order.append(node_id)
                    self.state.execution_count += self._accumulate_result_stats(
                        self.state.accumulated_usage, self.state.accumulated_metrics, node_result
                    )
                    if node_result.status == Status.COMPLETED:
                        self.state.completed_nodes.add(node_id)
                        completed_batch.add(node_id)
                    else:
                        self.state.failed_nodes.add(node_id)
                next_ready = self._find_ready(completed_batch) if completed_batch else []
                if next_ready:
                    self._emit(
                        "handoff",
                        from_node=", ".join(sorted(completed_batch)),
                        to_node=", ".join(next_ready),
                        message=f"Transitioning to {', '.join(next_ready)}",
                    )
                ready = next_ready
            if self.state.status == Status.EXECUTING:
                self.state.status = Status.FAILED if self.state.failed_nodes and not self.state.completed_nodes else Status.COMPLETED
                result.status = self.state.status
        except Exception as error:
            self.state.status = Status.FAILED
            result.status = Status.FAILED
            self._emit("error", message=str(error))

        result.results = dict(self.state.results)
        result.node_history = list(self.state.execution_order)
        result.execution_order = list(self.state.execution_order)
        result.completed_nodes = len(self.state.completed_nodes)
        result.failed_nodes = len(self.state.failed_nodes)
        result.accumulated_usage = self.state.accumulated_usage
        result.accumulated_metrics = self.state.accumulated_metrics
        result.execution_count = self.state.execution_count
        result.execution_time = now() - start
        self._emit(
            "result",
            status=result.status.value,
            completed=len(self.state.completed_nodes),
            failed=len(self.state.failed_nodes),
            execution_time=round(result.execution_time, 2),
        )
        return result

    def serialize_state(self) -> dict[str, Any]:
        return {
            "type": "graph",
            "id": self.id,
            "task": self.state.task,
            "status": self.state.status.value,
            "completed_nodes": sorted(self.state.completed_nodes),
            "failed_nodes": sorted(self.state.failed_nodes),
            "execution_order": list(self.state.execution_order),
            "results": {k: v.to_dict() for k, v in self.state.results.items()},
        }

    def deserialize_state(self, payload: dict[str, Any]) -> None:
        self.state = GraphState(task=str(payload.get("task", "")))
        self.state.status = Status(payload.get("status", "pending"))
        self.state.completed_nodes = set(payload.get("completed_nodes") or [])
        self.state.failed_nodes = set(payload.get("failed_nodes") or [])
        self.state.execution_order = list(payload.get("execution_order") or [])
        self.state.results = {
            k: NodeResult.from_dict(v) for k, v in (payload.get("results") or {}).items()
        }
