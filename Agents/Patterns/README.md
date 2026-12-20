# agentverse/patterns

Agentic control-loop templates — the "pick a template" layer.

All patterns implement `AgenticPattern` (Strategy + Template Method).
They contain ONLY reasoning logic; all I/O flows through `PatternContext`
(llm, tools, memory, rag, events) — provider-agnostic + observable.

| File | Pattern | Best for |
|---|---|---|
| `base.py` | `AgenticPattern`, `PatternContext`, `PatternResult` | contract |
| `react.py` | Thought→Action→Observation | tool-heavy exploration |
| `plan_execute.py` | Planner/Executor/Replanner | multi-step structured tasks |
| `reflexion.py` | generate→evaluate→critique→retry | quality-critical output |
| `routing.py` | classify→dispatch | intent routing, cost tiers |
| `orchestrator.py` | decompose→fan-out→synthesize | research, aggregation |
| `evaluator_optimizer.py` | generate↔evaluate loop | rubric-scored drafting |
| `tool_calling.py` | direct function calling | fast action tasks |
| `multi_agent.py` | role team + hand-offs + blackboard | collaboration |
| `human_gate.py` | decorator wrapping any pattern | approvals, HITL |
| `chain.py` | sequential step pipeline | simple transforms |
| `registry.py` | `PatternRegistry` | `pattern: "react"` config resolution |

See `documentation/04-agentic-templates.md` for selection guide.
