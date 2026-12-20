# 12 — Universal Workflow, Node & Tool Adapters

Plug **anything** into AgentVerse with minimal boilerplate:
- **LangGraph** compiled graphs (`StateGraph(...).compile()`) — whole graph OR individual nodes
- **Pure Python** callables and multi-step pipelines
- **Individual node functions** (`register_node_as_tool`)
- **Individual custom tools** (`register_custom_tool`)
- **Context / Memory / RAG / DB hooks** (`state_enricher`, `result_sink`)
- **Lazy prompt & skill references** (`prompt_id`, `skills`)

---

## Core API (`Workflows/Core/adapters.py`)

| Helper / Class | Purpose |
| --- | --- |
| `WorkflowAdapter` | Universal adapter wrapping any `runner`, `nodes`, `tools`, `state_enricher`, `result_sink` |
| `LangGraphAdapter` | Subclass for compiled LangGraph graphs (auto-discovers `.nodes`, duck-typed on `.invoke`) |
| `register_workflow_as_tool` | Expose any workflow runner as one tool on a harness |
| `register_node_as_tool` | Expose a single node function as a standalone tool |
| `register_custom_tool` | Expose any Python function as a tool |
| `attach_flow_plugins` | Auto-discovers `ADAPTER` and/or `register_tools(harness, runtime_context)` in `Workflows/Flows/*/workflow.py` |
| `get_flow_adapter` | Lookup an exported `ADAPTER` by `workflow_id` |

---

## Quick Start — Plug a LangGraph Workflow

1. Copy [LangGraphTemplate/workflow.py](file:///c:/Users/kunal/OneDrive/文档/Golden%20Projects/AgentHarnessModule/Workflows/Templates/LangGraphTemplate/workflow.py) to `Workflows/Flows/<YourFlow>/workflow.py`.
2. Export `WORKFLOW_SPEC` and `ADAPTER`:

```python
from Workflows.Core import LangGraphAdapter

ADAPTER = LangGraphAdapter(
    workflow_id="my-flow",
    compiled_graph=my_compiled_graph,
    nodes={"step_a": node_a, "step_b": node_b},   # exposed as my_flow_node_step_a, my_flow_node_step_b
    tools={"my_lookup": my_lookup_fn},            # exposed as my_lookup
    state_enricher=inject_memory_and_db,          # runs before invoke
    result_sink=persist_to_memory_or_db,          # runs after invoke
    prompt_id="coding/cli-agents/terminal-engineer",
    skills=["coding/cli-engineering"],
)
```

3. Restart `python main.py`:
   - `AgentVerseBuilder.build()` automatically attaches `run_my_flow`, `my_flow_node_step_a`, `my_flow_node_step_b`, and `my_lookup` to the agent harness.
   - `GET /v1/workflows` reports `has_adapter: true` and `adapter_tools`.
   - `POST /v1/workflows/my-flow/run` invokes `ADAPTER.invoke(...)` directly with `user_id` and `memory_path`.

---

## Selective Exposure Flags

Control exactly what each agent sees:
- `expose_whole=True/False` — expose/hide `run_<workflow_id>`
- `expose_nodes=True/False` — expose/hide individual node tools
- `expose_tools=True/False` — expose/hide standalone custom tools

---

## Native `WorkflowBuilder`

`WorkflowBuilder.build()` now materializes pending edges into a real `WorkflowGraph` with `validate()`, `successors()`, `predecessors()`, `to_dict()`, and `to_mermaid()`.
