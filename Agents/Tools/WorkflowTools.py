"""Workflow-action tools exposed to the Harness agent.

Lets the Base HarnessAgent (and any agent built on it) drive the Hyperflow
workflow engine directly:

  list_workflow_node_types()            -> full executable node catalog
  execute_workflow_node(type, data)     -> run any node via Core /action/execute
  build_workflow(prompt)                -> NL -> {nodes, edges} canvas graph
  run_workflow(nodes, edges, input)     -> deploy+run a generated graph

All calls go through the local Core backend (default http://127.0.0.1:8000);
override with HYPERFLOW_CORE_URL.
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput

_CORE = os.environ.get("HYPERFLOW_CORE_URL", "http://127.0.0.1:8000").rstrip("/")
_NODE = os.environ.get("HYPERFLOW_NODE_URL", "http://127.0.0.1:3000").rstrip("/")
_MAX = 6000


def _clip(text: str, n: int = _MAX) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[:n] + "\n…[truncated]"


def _post(path: str, payload: dict, timeout: float = 60.0):
    req = urllib.request.Request(
        f"{_CORE}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"success": False, "error": f"Core backend unreachable: {exc}"}


def _get(path: str, timeout: float = 15.0):
    try:
        with urllib.request.urlopen(f"{_CORE}{path}", timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"success": False, "error": f"Core backend unreachable: {exc}"}


def register_workflow_tools(registry, agent=None, **kwargs) -> None:
    """Register workflow-node tools onto the Harness ToolRegistry."""

    def list_workflow_node_types() -> ToolOutput:
        """List every executable Hyperflow workflow node type with descriptions.
        Call this before building or running a workflow so you only use valid types."""
        res = _get("/nodes/catalog")
        nodes = res.get("nodes") or []
        lines = [f"{n.get('type')} ({n.get('category','')}): {n.get('label','')} — {n.get('desc','')}"
                 for n in nodes]
        return ToolOutput(text=_clip("\n".join(lines) or "(catalog empty)"))

    def execute_workflow_node(node_type: str, data: str = "{}") -> ToolOutput:
        """Execute a single Hyperflow workflow node by type.

        node_type: one of the catalog types (e.g. 'chain', 'browser_automation',
        'base_agent', 'http', 'script_py', 'ds_list', 'logic_if', 'win_click').
        data: JSON object merged into the node payload — include 'prompt',
        'selector', 'value', 'url', 'provider', 'model', 'apiKey', 'inputContext',
        'outputVar', etc. as needed by that node type."""
        try:
            payload = json.loads(data) if isinstance(data, str) else (data or {})
        except Exception:
            return ToolOutput(text=f"Invalid JSON in data: {data[:200]}", is_error=True)
        if not isinstance(payload, dict):
            return ToolOutput(text="data must be a JSON object", is_error=True)
        payload["type"] = node_type
        payload.setdefault("label", node_type)
        res = _post("/action/execute", payload, timeout=300.0)
        ok = bool(res.get("success"))
        out = res.get("output", res.get("error") or res)
        text = json.dumps(out, ensure_ascii=False, default=str) if not isinstance(out, str) else out
        return ToolOutput(text=_clip(text), is_error=not ok)

    def build_workflow(prompt: str, provider: str = "", model: str = "",
                       api_key: str = "") -> ToolOutput:
        """Convert a natural-language request into a Hyperflow canvas workflow.

        ALWAYS prefer this tool — NOT build_agent/build_automation — whenever the
        user asks to 'build/make/create a workflow', 'automation on the canvas',
        or describes steps involving nodes (browser, LLM, HTTP, SQL, Excel,
        Windows UI, data/logic nodes). build_agent/build_automation create
        Harness-native agent specs; this tool creates the visual node graph the
        user sees in AgentDashboard.

        The generated graph is returned as JSON — the user places it on the
        AgentDashboard canvas via the "Build workflow with AI" button or the
        run_workflow tool. Do NOT expect it to appear on canvas by itself.

        Returns JSON {nodes, edges}."""
        res = _post("/workflow/from-prompt", {
            "prompt": prompt,
            "provider": provider,
            "model": model,
            "apiKey": api_key,
        }, timeout=120.0)
        if not res.get("success"):
            return ToolOutput(text=f"build_workflow failed: {res.get('error')}", is_error=True)
        graph = {"nodes": res.get("nodes"), "edges": res.get("edges")}
        return ToolOutput(text=_clip(
            "Workflow graph generated (place on canvas via the dashboard's "
            "'Build workflow with AI' button, or run with run_workflow). "
            "Graph: " + json.dumps(graph, ensure_ascii=False, default=str)))

    def run_workflow(nodes_json: str, edges_json: str = "[]",
                     input_text: str = "") -> ToolOutput:
        """Deploy and run a workflow graph on the local orchestrator.

        nodes_json / edges_json: JSON arrays as produced by build_workflow.
        input_text: optional seed value exposed to the first node as 'task'."""
        try:
            nodes = json.loads(nodes_json) if isinstance(nodes_json, str) else nodes_json
            edges = json.loads(edges_json) if isinstance(edges_json, str) else (edges_json or [])
        except Exception as exc:
            return ToolOutput(text=f"Invalid nodes/edges JSON: {exc}", is_error=True)
        # Run via the Node orchestrator — it owns the DAG executor + SSE events.
        req = urllib.request.Request(
            f"{_NODE}/api/run-graph",
            data=json.dumps({"nodes": nodes, "edges": edges, "input": input_text}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=600.0) as resp:
                res = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return ToolOutput(text=f"Orchestrator unreachable: {exc}", is_error=True)
        text = json.dumps(res, ensure_ascii=False, default=str)
        return ToolOutput(text=_clip(text), is_error=not res.get("success", True))

    registry.register(list_workflow_node_types, name="list_workflow_node_types",
                      risk=Risk.READ)
    registry.register(execute_workflow_node, name="execute_workflow_node",
                      risk=Risk.DANGEROUS)
    registry.register(build_workflow, name="build_workflow", risk=Risk.READ)
    registry.register(run_workflow, name="run_workflow", risk=Risk.DANGEROUS)
    # Aliases — models often invent plausible names for these tools
    for alias, fn, rk in (
        ("list_node_types", list_workflow_node_types, Risk.READ),
        ("workflow_node_types", list_workflow_node_types, Risk.READ),
        ("run_node", execute_workflow_node, Risk.DANGEROUS),
        ("execute_node", execute_workflow_node, Risk.DANGEROUS),
        ("create_workflow", build_workflow, Risk.READ),
        ("generate_workflow", build_workflow, Risk.READ),
        ("apply_workflow", run_workflow, Risk.DANGEROUS),
        ("execute_workflow", run_workflow, Risk.DANGEROUS),
    ):
        try:
            registry.register(fn, name=alias, risk=rk)
        except Exception:
            pass
