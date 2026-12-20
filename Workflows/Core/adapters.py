"""Universal Workflow, Node & Tool Adapters for AgentVerse.

Plugs ANY external or internal execution unit into the agent harness:
  * LangGraph compiled graphs (`StateGraph(...).compile()`) — whole graph OR individual nodes
  * Pure Python callables / multi-step pipelines
  * Individual node functions (`register_node_as_tool`)
  * Individual custom tools (`register_custom_tool`)
  * Optional context/memory/RAG/DB hooks (`state_enricher`, `result_sink`)
  * Lazy prompt/skill references (`prompt_id`, `skills`)

Zero hard dependency on `langgraph` (duck-typed on `.invoke`).
"""
from __future__ import annotations

import importlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput

StateEnricher = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
ResultSink = Callable[[dict[str, Any], Any, dict[str, Any]], None]


def _safe_json(value: Any, limit: int = 16000) -> str:
    if isinstance(value, str):
        return value[:limit]
    try:
        text = json.dumps(value, indent=2, default=str)
    except Exception:
        text = str(value)
    return text[:limit]


def _parse_input_payload(raw: str, default_key: str = "input") -> dict[str, Any]:
    s = (raw or "").strip()
    if not s:
        return {}
    if s.startswith("{"):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {default_key: s}


def register_custom_tool(
    harness: Any,
    fn: Callable[..., Any],
    *,
    name: str | None = None,
    description: str | None = None,
    risk: Risk = Risk.READ,
) -> str:
    """Register any individual Python callable onto the harness as a tool."""
    tool_name = name or getattr(fn, "__name__", "custom_tool")
    if description:
        fn.__doc__ = description
    harness.tools.register(fn, name=tool_name, risk=risk)
    return tool_name


def register_node_as_tool(
    harness: Any,
    node_name: str,
    node_fn: Callable[[dict[str, Any]], Any],
    *,
    prefix: str = "node",
    description: str | None = None,
    risk: Risk = Risk.WORKSPACE_WRITE,
    state_enricher: StateEnricher | None = None,
    result_sink: ResultSink | None = None,
    runtime_context: dict[str, Any] | None = None,
) -> str:
    """Expose a single graph/workflow node function as a standalone callable tool."""
    tool_name = f"{prefix}_{node_name}".replace("-", "_").replace(" ", "_").lower()
    ctx = runtime_context or {}

    def _run_node(state_json: str = "{}") -> ToolOutput:
        state = _parse_input_payload(state_json, default_key="input")
        if state_enricher is not None:
            try:
                state = state_enricher(state, ctx)
            except Exception as exc:
                return ToolOutput(f"state_enricher failed for {tool_name}: {exc}", is_error=True)
        try:
            out = node_fn(state)
        except Exception as exc:
            return ToolOutput(f"Node '{node_name}' failed: {exc}", is_error=True)
        if result_sink is not None:
            try:
                result_sink(state, out, ctx)
            except Exception:
                pass
        return ToolOutput(_safe_json(out))

    _run_node.__doc__ = (
        description
        or f"Execute individual workflow node '{node_name}'. Pass JSON state (e.g. '{{\"input\": \"...\"}}')."
    )
    harness.tools.register(_run_node, name=tool_name, risk=risk)
    return tool_name


def register_workflow_as_tool(
    harness: Any,
    workflow_id: str,
    runner: Callable[[dict[str, Any]], Any],
    *,
    tool_name: str | None = None,
    description: str | None = None,
    default_input_key: str = "input",
    risk: Risk = Risk.WORKSPACE_WRITE,
    state_enricher: StateEnricher | None = None,
    result_sink: ResultSink | None = None,
    runtime_context: dict[str, Any] | None = None,
) -> str:
    """Expose an entire workflow (any callable) as a single harness tool."""
    name = (tool_name or f"run_workflow_{workflow_id}").replace("-", "_").replace(" ", "_").lower()
    ctx = runtime_context or {}

    def _run_wf(input_or_json: str) -> ToolOutput:
        state = _parse_input_payload(input_or_json, default_key=default_input_key)
        if state_enricher is not None:
            try:
                state = state_enricher(state, ctx)
            except Exception as exc:
                return ToolOutput(f"state_enricher failed for {name}: {exc}", is_error=True)
        try:
            out = runner(state)
        except Exception as exc:
            return ToolOutput(f"Workflow '{workflow_id}' failed: {exc}", is_error=True)
        if result_sink is not None:
            try:
                result_sink(state, out, ctx)
            except Exception:
                pass
        return ToolOutput(_safe_json(out))

    _run_wf.__doc__ = (
        description
        or f"Run workflow '{workflow_id}'. Pass plain text or a JSON state dict."
    )
    harness.tools.register(_run_wf, name=name, risk=risk)
    return name


@dataclass
class WorkflowAdapter:
    """Universal plug-in adapter attaching a workflow, its nodes, and tools to an agent."""

    workflow_id: str
    description: str = ""
    runner: Callable[[dict[str, Any]], Any] | None = None
    nodes: dict[str, Callable[[dict[str, Any]], Any]] = field(default_factory=dict)
    tools: dict[str, Callable[..., Any]] = field(default_factory=dict)
    default_input_key: str = "input"
    risk: Risk = Risk.WORKSPACE_WRITE
    state_enricher: StateEnricher | None = None
    result_sink: ResultSink | None = None
    prompt_id: str = ""
    skills: list[str] = field(default_factory=list)
    expose_whole: bool = True
    expose_nodes: bool = True
    expose_tools: bool = True

    def invoke(self, payload: Any, runtime_context: dict[str, Any] | None = None) -> Any:
        if self.runner is None:
            raise RuntimeError(f"WorkflowAdapter '{self.workflow_id}' has no runner configured.")
        state = (
            dict(payload)
            if isinstance(payload, dict)
            else _parse_input_payload(str(payload or ""), default_key=self.default_input_key)
        )
        ctx = runtime_context or {}
        if self.state_enricher is not None:
            state = self.state_enricher(state, ctx)
        out = self.runner(state)
        if self.result_sink is not None:
            try:
                self.result_sink(state, out, ctx)
            except Exception:
                pass
        return out

    def tool_names(self) -> dict[str, list[str]]:
        prefix = self.workflow_id.replace("-", "_").replace(" ", "_").lower()
        return {
            "workflow": [f"run_{prefix}"] if (self.expose_whole and self.runner is not None) else [],
            "nodes": [f"{prefix}_node_{n}" for n in self.nodes] if self.expose_nodes else [],
            "tools": list(self.tools.keys()) if self.expose_tools else [],
        }

    def attach(self, harness: Any, runtime_context: dict[str, Any] | None = None) -> list[str]:
        """Register the whole workflow, individual nodes, and custom tools on `harness`."""
        registered: list[str] = []
        prefix = self.workflow_id.replace("-", "_").replace(" ", "_").lower()
        ctx = {
            "workflow_id": self.workflow_id,
            "prompt_id": self.prompt_id,
            "skills": list(self.skills),
            **(runtime_context or {}),
        }

        if self.expose_whole and self.runner is not None:
            registered.append(
                register_workflow_as_tool(
                    harness,
                    self.workflow_id,
                    self.runner,
                    tool_name=f"run_{prefix}",
                    description=self.description or f"Run workflow '{self.workflow_id}'.",
                    default_input_key=self.default_input_key,
                    risk=self.risk,
                    state_enricher=self.state_enricher,
                    result_sink=self.result_sink,
                    runtime_context=ctx,
                )
            )

        if self.expose_nodes:
            for node_name, node_fn in self.nodes.items():
                if not callable(node_fn):
                    continue
                registered.append(
                    register_node_as_tool(
                        harness,
                        node_name,
                        node_fn,
                        prefix=f"{prefix}_node",
                        description=(getattr(node_fn, "__doc__", None) or f"Run node '{node_name}' from workflow '{self.workflow_id}'."),
                        risk=self.risk,
                        state_enricher=self.state_enricher,
                        result_sink=self.result_sink,
                        runtime_context=ctx,
                    )
                )

        if self.expose_tools:
            for tool_name, tool_fn in self.tools.items():
                if callable(tool_fn):
                    registered.append(register_custom_tool(harness, tool_fn, name=tool_name, risk=self.risk))

        return registered


class LangGraphAdapter(WorkflowAdapter):
    """Plug any compiled LangGraph (`StateGraph(...).compile()`) into AgentVerse.

    Automatically exposes:
      * Whole graph:   `run_<workflow_id>`
      * Each node:     `<workflow_id>_node_<node_name>` (explicit `nodes` dict or auto-discovered from `graph.nodes`)
      * Custom tools:  any extra tools passed via `tools={...}`
    """

    def __init__(
        self,
        workflow_id: str,
        compiled_graph: Any,
        *,
        description: str = "",
        nodes: dict[str, Callable[[dict[str, Any]], Any]] | None = None,
        tools: dict[str, Callable[..., Any]] | None = None,
        default_input_key: str = "input",
        config_factory: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        state_enricher: StateEnricher | None = None,
        result_sink: ResultSink | None = None,
        prompt_id: str = "",
        skills: list[str] | None = None,
        risk: Risk = Risk.WORKSPACE_WRITE,
        expose_whole: bool = True,
        expose_nodes: bool = True,
        expose_tools: bool = True,
    ) -> None:
        self.compiled_graph = compiled_graph
        self.config_factory = config_factory

        def _invoke_graph(state: dict[str, Any]) -> Any:
            if config_factory is not None:
                return compiled_graph.invoke(state, config=config_factory(state))
            return compiled_graph.invoke(state)

        discovered_nodes: dict[str, Callable[[dict[str, Any]], Any]] = dict(nodes or {})
        if not discovered_nodes and expose_nodes:
            # Auto-discover runnable nodes from LangGraph's compiled graph (when available)
            raw_nodes = getattr(compiled_graph, "nodes", None)
            if isinstance(raw_nodes, dict):
                for n_name, n_obj in raw_nodes.items():
                    if str(n_name).startswith("__"):
                        continue
                    if callable(getattr(n_obj, "invoke", None)):
                        discovered_nodes[str(n_name)] = (lambda fn: lambda s: fn.invoke(s))(n_obj)
                    elif callable(n_obj):
                        discovered_nodes[str(n_name)] = n_obj

        super().__init__(
            workflow_id=workflow_id,
            description=description or f"Execute LangGraph workflow '{workflow_id}'.",
            runner=_invoke_graph,
            nodes=discovered_nodes,
            tools=dict(tools or {}),
            default_input_key=default_input_key,
            risk=risk,
            state_enricher=state_enricher,
            result_sink=result_sink,
            prompt_id=prompt_id,
            skills=list(skills or []),
            expose_whole=expose_whole,
            expose_nodes=expose_nodes,
            expose_tools=expose_tools,
        )


def attach_flow_plugins(
    harness: Any,
    *,
    workflow_ids: list[str] | None = None,
    runtime_context: dict[str, Any] | None = None,
    flows_pkg: str = "Workflows.Flows",
) -> dict[str, list[str]]:
    """Auto-discover and attach `ADAPTER` and/or `register_tools(harness, context)` from `Workflows/Flows/*/workflow.py`.

    Returns `{workflow_id: [registered_tool_names...]}`.
    """
    attached: dict[str, list[str]] = {}
    selected = set(workflow_ids) if workflow_ids else None
    try:
        pkg = importlib.import_module(flows_pkg)
        pkg_dir = Path(pkg.__file__).parent
    except Exception:
        return attached

    for d in sorted(pkg_dir.iterdir()):
        if not d.is_dir() or d.name.startswith(("_", ".")) or not (d / "workflow.py").exists():
            continue
        try:
            mod = importlib.import_module(f"{flows_pkg}.{d.name}.workflow")
        except Exception:
            continue
        spec = getattr(mod, "WORKFLOW_SPEC", None)
        wf_id = getattr(spec, "workflow_id", d.name.lower())
        if selected is not None and wf_id not in selected and d.name not in selected:
            continue

        registered: list[str] = []
        adapter = getattr(mod, "ADAPTER", None)
        if isinstance(adapter, WorkflowAdapter):
            try:
                registered.extend(adapter.attach(harness, runtime_context=runtime_context))
            except Exception:
                pass
        reg_fn = getattr(mod, "register_tools", None)
        if callable(reg_fn):
            try:
                try:
                    reg_fn(harness, runtime_context=runtime_context)
                except TypeError:
                    reg_fn(harness)
                registered.append(f"{wf_id}:register_tools")
            except Exception:
                pass
        if registered:
            attached[wf_id] = registered
    return attached


def get_flow_adapter(workflow_id: str, flows_pkg: str = "Workflows.Flows") -> WorkflowAdapter | None:
    """Lookup an `ADAPTER` instance exported by a flow matching `workflow_id`."""
    try:
        pkg = importlib.import_module(flows_pkg)
        pkg_dir = Path(pkg.__file__).parent
    except Exception:
        return None
    for d in sorted(pkg_dir.iterdir()):
        if not d.is_dir() or d.name.startswith(("_", ".")) or not (d / "workflow.py").exists():
            continue
        try:
            mod = importlib.import_module(f"{flows_pkg}.{d.name}.workflow")
        except Exception:
            continue
        spec = getattr(mod, "WORKFLOW_SPEC", None)
        wf_id = getattr(spec, "workflow_id", d.name.lower())
        adapter = getattr(mod, "ADAPTER", None)
        if isinstance(adapter, WorkflowAdapter) and wf_id == workflow_id:
            return adapter
    return None
