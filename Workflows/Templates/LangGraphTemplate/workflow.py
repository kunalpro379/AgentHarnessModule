"""Copy-paste template for plugging ANY LangGraph workflow + individual nodes + custom tools
(with optional Memory, RAG, DB, Prompt, and Skill hooks) into AgentVerse.

Copy this folder to `Workflows/Flows/<YourFlow>/` and restart the server.
It will be auto-discovered by:
  * `Workflows.Registry.loader.load_flows()`
  * `Workflows.Core.adapters.attach_flow_plugins()` (called in `AgentVerseBuilder.build()`)
"""
from __future__ import annotations

from typing import Any

from Workflows.Core import LangGraphAdapter, WorkflowBuilder
from Workflows.Registry import WorkflowSpec


# ---------------------------------------------------------------------------
# 1. Individual Node Functions (callable standalone OR inside your LangGraph)
# ---------------------------------------------------------------------------

def node_analyze(state: dict[str, Any]) -> dict[str, Any]:
    """Analyze the incoming task using injected memory/context."""
    text = str(state.get("input") or "")
    return {**state, "analysis": f"Analyzed ({len(text)} chars): {text[:120]}"}


def node_execute(state: dict[str, Any]) -> dict[str, Any]:
    """Execute the core workflow step using prior analysis."""
    return {**state, "result": f"Executed based on -> {state.get('analysis', '')}"}


# ---------------------------------------------------------------------------
# 2. Optional Custom Tool(s) exposed directly to the agent
# ---------------------------------------------------------------------------

def my_custom_lookup(key: str) -> str:
    """Example standalone helper tool attached alongside this workflow."""
    return f"Lookup result for '{key}'"


# ---------------------------------------------------------------------------
# 3. Context / Memory / DB Hooks (customize as needed)
# ---------------------------------------------------------------------------

def enrich_state(state: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """Inject user_id, memory path, DB DSN, or prompt metadata before running."""
    return {
        **state,
        "_user_id": ctx.get("user_id", "default"),
        "_memory_path": ctx.get("memory_path", ""),
        "_prompt_id": ctx.get("prompt_id", ""),
    }


def save_result(state: dict[str, Any], output: Any, ctx: dict[str, Any]) -> None:
    """Persist outputs back to memory, RAG, or SQL Server if desired."""
    # Example: write a note into ctx["memory_path"] or log to SQL Server
    return None


# ---------------------------------------------------------------------------
# 4. Build your LangGraph (replace fallback with real StateGraph(...).compile())
# ---------------------------------------------------------------------------

class _FallbackGraph:
    """Runs the same node sequence even when `langgraph` is not installed."""

    def __init__(self, steps):
        self.nodes = dict(steps)

    def invoke(self, state: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
        cur = dict(state)
        for _name, fn in self.nodes.items():
            cur = fn(cur)
        return cur


def _compile_graph():
    try:
        from langgraph.graph import END, StateGraph  # type: ignore

        sg = StateGraph(dict)
        sg.add_node("analyze", node_analyze)
        sg.add_node("execute", node_execute)
        sg.set_entry_point("analyze")
        sg.add_edge("analyze", "execute")
        sg.add_edge("execute", END)
        return sg.compile()
    except Exception:
        return _FallbackGraph([("analyze", node_analyze), ("execute", node_execute)])


# ---------------------------------------------------------------------------
# 5. Export WORKFLOW_SPEC + ADAPTER (auto-attached to AgentVerse harness!)
# ---------------------------------------------------------------------------

ADAPTER = LangGraphAdapter(
    workflow_id="langgraph-template",
    compiled_graph=_compile_graph(),
    description="Template LangGraph workflow exposing whole graph, individual nodes, and custom tools.",
    nodes={"analyze": node_analyze, "execute": node_execute},
    tools={"my_custom_lookup": my_custom_lookup},
    state_enricher=enrich_state,
    result_sink=save_result,
    prompt_id="coding/cli-agents/terminal-engineer",  # lazy-loaded from .agents/prompts/
    skills=["coding/cli-engineering"],                 # lazy-loaded from .agents/skills/
)


def build() -> WorkflowBuilder:
    return (
        WorkflowBuilder("langgraph-template", name="LangGraph Template")
        .transform("analyze", lambda s: node_analyze(getattr(s, "vars", {})))
        .transform("execute", lambda s: node_execute(getattr(s, "vars", {})))
        .edge("analyze", "execute")
        .edge("execute", "__end__")
    )


WORKFLOW_SPEC = WorkflowSpec(
    workflow_id="langgraph-template",
    name="LangGraph Template",
    builder=build,
    prompt_refs=["coding/cli-agents/terminal-engineer"],
    triggers=["langgraph_example", "template"],
    priority=0,
    description="Copy-paste LangGraph template with individual nodes, tools, memory/DB hooks, and lazy prompt/skill refs.",
    tags=["template", "langgraph", "adapter"],
)
