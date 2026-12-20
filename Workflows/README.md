# Workflows

Graph-based workflow engine — the user-facing orchestration layer.

## Layout

| Path | Contents |
|---|---|
| `Core/` | Engine internals: `node.py` (`WorkflowNode`, `NodeKind`, `NodeResult`), `edge.py`, `graph.py` (topo sort, cycle detection, JSON/mermaid export), `engine.py` (`WorkflowEngine`, checkpoints, parallel fan-out, human-gate resume), `builder.py` (fluent `WorkflowBuilder`), `nodes/` re-exports. |
| `Registry/` | `WorkflowRegistry` + `WorkflowSpec` — catalog of graph and agent-guided workflows (id, optional builder, prompt refs, triggers, priority, tags, execution mode). |
| `Context/` | `WorkflowContextBuilder` — merges registry + prompt refs into the agent's run context ("kab kya kaise run hoga"). |
| `Flows/` | One folder per workflow (`OrderSupport/`, `ContentGeneration/`, `WebBrowsing/`, `CodingAgent/`, `Research/`, …) — `workflow.py` + `WORKFLOW_SPEC`, `prompts/`, `nodes/`. See `Flows/README.md`. |
| `Templates/` | Schema-ready workflow folder template — copy `WorkflowTemplate/` to start a new flow. |

## How it fits together

```
Flows/<Name>/workflow.py ──WORKFLOW_SPEC──▶ load_flows() ──▶ WorkflowRegistry ──┐
PromptRegistry ────────────────────────────────────────────────────────────────┤
                                                                               ▼
                                                                    WorkflowContextBuilder
                                                                               │
                                                                               ▼
                                              agent context: catalog,
                                              intent→workflow match,
                                              prompt bindings, run order
```

Agent-guided workflows are selected from the registered catalog at agent build time and run inside the regular harness tool loop. The web-browsing and research workflows use the read-only `web_search` and `fetch_url` tools; coding uses the configured workspace tools. Graph workflows continue to use their registered builders.

Execution guarantees (unchanged):
- deterministic single-writer state machine (checkpointable)
- every node transition → `StateMachine.transition` + `Checkpoint`
- PARALLEL nodes → `asyncio.gather` fan-in barrier
- HUMAN nodes → `WAITING_HUMAN` + `HumanInputRequired` event → `resume()`
