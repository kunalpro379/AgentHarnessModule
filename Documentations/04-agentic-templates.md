# 04 — Agentic Pattern Templates

Patterns are **pluggable control loops**. A user picks one per agent/workflow
node via config (`pattern: react`) or code. All implement `AgenticPattern`
(see `agentverse/patterns/base.py`).

## Pattern catalog

### 1. ReAct (`patterns/react.py`)
Thought → Action → Observation loop. Best for tool-heavy exploratory tasks.
- Config: `max_iterations`, `allowed_tools`, `observation_template`
- Emits `ThoughtEvent`, `ActionEvent`, `ObservationEvent`

### 2. Plan-and-Execute (`patterns/plan_execute.py`)
Planner LLM produces a step list → executor runs steps (possibly re-planning
on failure). Best for multi-step deterministic-ish tasks.
- Config: `replan_on_failure`, `parallel_steps`, `plan_schema`
- Classes: `Planner`, `Executor`, `Replanner`

### 3. Reflexion (`patterns/reflexion.py`)
Actor → Evaluator → Self-Reflection stored in episodic memory → retry.
Best for quality-critical generation.
- Config: `max_reflections`, `evaluator_prompt`, `critique_memory`

### 4. Routing (`patterns/routing.py`)
Classifier routes input to one of N specialist sub-agents/handlers.
Best for intent dispatch, cost-tiering.
- Config: `routes: {name → agent_spec | handler}`

### 5. Orchestrator-Workers (`patterns/orchestrator.py`)
Orchestrator decomposes task → fans out to worker agents → synthesizes.
Best for research, multi-source aggregation.
- Config: `worker_pool`, `synthesis_prompt`, `max_workers`

### 6. Evaluator-Optimizer (`patterns/evaluator_optimizer.py`)
Generator ↔ Evaluator loop until score threshold. Best for drafting,
translation, code-gen with rubric.
- Config: `rubric`, `threshold`, `max_rounds`

### 7. Tool-Calling (`patterns/tool_calling.py`)
Single-shot structured tool calls (no explicit reasoning trace). Fastest;
best for simple action tasks.
- Config: `tools`, `response_format`

### 8. Multi-Agent (`patterns/multi_agent.py`)
Shared-state agent team with hand-off protocol (manager, reviewer,
specialist roles). Built on top of the runtime, not a separate loop.
- Config: `agents[]`, `handoff_rules`, `shared_memory_namespace`

### 9. Human-in-the-Loop (`patterns/human_gate.py`)
Pattern decorator: pauses at checkpoints, emits `HumanInputRequired`,
resumes on approval. Works with any pattern.

### 10. Sequential Chain (`patterns/chain.py`)
Pipeline of prompts/steps, output of one feeds the next. No branching.

## Pattern contract

```python
class AgenticPattern(ABC):
    name: str
    async def run(self, ctx: PatternContext) -> PatternResult: ...
    async def should_continue(self, ctx) -> bool: ...   # for loops
    async def finalize(self, ctx) -> PatternResult: ... # cleanup/report
```

`PatternContext` bundles: messages, memory handles, tool executor,
RAG retriever, state bag, event emitter, LLM router. Patterns never touch
providers directly — everything goes through context → testability +
observability for free.

## Choosing a template (user guide)

| Use case | Pattern |
|---|---|
| Customer support bot w/ tools | ReAct + Human gate |
| Research report | Orchestrator-Workers |
| Data extraction to API | Tool-Calling |
| Code review loop | Evaluator-Optimizer |
| Multi-domain assistant | Routing → specialists |
| Long document drafting | Reflexion |
