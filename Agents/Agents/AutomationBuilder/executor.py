"""Compile a WorkflowSpec into a MultiAgents GraphBuilder.

Node executors are plain callables ``fn(node_input, graph_state) -> str``:
  agent    -> RunnableAgent.run() (own Harness + workspace per node)
  llm      -> single model.complete via call_text
  function -> AutomationBuilder.functions registry / dotted path
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from Agents.Agents.AgentBuilder.builder import AgentBuilder
from Agents.Agents.AutomationBuilder import functions
from Agents.Agents.AutomationBuilder.workflow_spec import (
    NodeSpec, WorkflowSpec)
from Agents.Agents.DesignPatterns._base import call_text
from Agents.MultiAgents.Graph import GraphBuilder
from Agents.Paths import agents_dir

if TYPE_CHECKING:
    from Agents.LLM.Model import ModelProvider


def _node_workspace(spec: WorkflowSpec, node: NodeSpec,
                    base: Path) -> Path:
    if node.workspace:
        p = Path(node.workspace)
        return (p if p.is_absolute() else (base / p)).resolve()
    return (agents_dir(base) / "sandbox" / spec.name / node.id)


def _upstream_texts(spec: WorkflowSpec, node_id: str, state) -> list[str]:
    texts: list[str] = []
    for e in spec.edges:
        if e.to != node_id:
            continue
        res = getattr(state, "results", {}).get(e.from_)
        if res is None:
            continue
        try:
            txt = res.text()
        except Exception:
            txt = str(getattr(res, "result", "") or "")
        if txt:
            texts.append(txt)
    return texts


def _step_input(spec: WorkflowSpec, node: NodeSpec, node_input: str,
                state) -> str:
    """Clean input for llm/function nodes: task + raw upstream outputs."""
    parts: list[str] = []
    if node.task:
        parts.append(node.task)
    parts.extend(_upstream_texts(spec, node.id, state))
    text = "\n\n".join(p for p in parts if p).strip()
    return text or node_input or getattr(state, "task", "") or ""


def _agent_runner(spec: WorkflowSpec, node: NodeSpec, *,
                  base_ws: Path, agent_builder: AgentBuilder,
                  model: "ModelProvider"):
    node_ws = _node_workspace(spec, node, base_ws)
    node_ws.mkdir(parents=True, exist_ok=True)

    bp_source: dict[str, Any] | str
    if isinstance(node.agent, dict):
        data = dict(node.agent)
        data.setdefault("name", f"{spec.name}-{node.id}")
        for key in ("preset", "max_steps", "sandbox"):
            val = getattr(node, key)
            if val is not None:
                data[key] = val
        data["workspace"] = str(node_ws)
        bp_source = data
    else:
        bp_source = str(node.agent)

    # node-level design-pattern override: works for inline blueprints and for
    # named stored agents (loaded, patched, re-instantiated as a dict)
    if node.pattern:
        if isinstance(bp_source, dict):
            bp_source.setdefault("pattern", node.pattern)
            if node.pattern_params:
                bp_source.setdefault(
                    "pattern_params", dict(node.pattern_params))
        else:
            try:
                bp = agent_builder.load_blueprint(str(node.agent)).to_dict()
                bp["pattern"] = node.pattern
                if node.pattern_params:
                    bp["pattern_params"] = dict(node.pattern_params)
                bp["workspace"] = str(node_ws)
                bp_source = bp
            except Exception:
                pass  # keep the stored agent's own pattern

    agent = agent_builder.instantiate(
        bp_source, workspace=node_ws, model=model)
    for w in getattr(agent, "warnings", []) or []:
        agent_builder.warnings.append(w)

    def run(inp: str, state) -> str:
        task = node.task or inp
        result = agent.run(task)
        status = getattr(result, "status", "done")
        text = getattr(result, "text", "") or ""
        if status not in ("done", "completed"):
            raise RuntimeError(f"agent node {node.id!r} failed: {text[:300]}")
        return text

    return run


def _llm_runner(spec: WorkflowSpec, node: NodeSpec, *,
                model: "ModelProvider"):
    system = node.prompt or (
        "You are a precise automation step. Complete the task and reply "
        "with only the result content.")

    def run(inp: str, state) -> str:
        user = _step_input(spec, node, inp, state)
        return call_text(model, system, user)

    return run


def _function_runner(spec: WorkflowSpec, node: NodeSpec, *,
                     base_ws: Path):
    fn = functions.resolve(node.function)
    node_ws = _node_workspace(spec, node, base_ws)

    def run(inp: str, state) -> str:
        params = dict(node.params or {})
        params.setdefault("workspace", str(node_ws))
        params["automation"] = spec.name
        params["node"] = node.id
        user = _step_input(spec, node, inp, state)
        return str(fn(user, params))

    return run


def compile_graph(spec: WorkflowSpec, *, workspace: str | Path,
                  model: "ModelProvider",
                  agent_builder: AgentBuilder | None = None,
                  event_emitter=None) -> GraphBuilder:
    """WorkflowSpec -> GraphBuilder ready for Graph(parent=None).run(task)."""
    base_ws = Path(workspace).resolve()
    ab = agent_builder or AgentBuilder(base_ws, model=model)

    builder = GraphBuilder(id=f"auto:{spec.name}")
    max_timeout = 600.0
    for node in spec.nodes:
        if node.type == "agent":
            executor = _agent_runner(
                spec, node, base_ws=base_ws, agent_builder=ab, model=model)
        elif node.type == "llm":
            executor = _llm_runner(spec, node, model=model)
        else:
            executor = _function_runner(spec, node, base_ws=base_ws)
        timeout = float((node.params or {}).get("timeout", 0) or 0)
        if timeout > 0:
            max_timeout = max(max_timeout, timeout)
        builder.add_node(node.id, executor=executor, role=node.id,
                         max_steps=int(node.max_steps or 15),
                         spec={"task": node.task, "join": bool(node.join)})
    for edge in spec.edges:
        builder.add_edge(edge.from_, edge.to, condition=edge.condition)
    builder.set_node_timeout(max_timeout)
    return builder
