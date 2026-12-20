"""Harness-backed execution for the full DesignPatterns catalog.

Every catalog pattern is reused unmodified: it receives ``harness.model`` for
its own LLM calls, and any tool/agent callbacks it accepts are bound to the
Harness — tool calls go through ``harness.tools`` + ``harness.policy``
(HITL/permissions), and agentic workers go through ``harness.run`` under a
lock so parallel patterns stay safe on the shared Harness.
"""
from __future__ import annotations

import itertools
import json
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from Agents.Agents.AgentBuilder.spec import AgentBlueprint
from Agents.Agents.AgentResult import AgentResult
from Agents.Agents.DesignPatterns import PATTERN_CATALOG, get_pattern
from Agents.Agents.DesignPatterns._base import call_text

UNSUPPORTED_PATTERNS = {
    "B5_context_budget": "context budgeting utility, not a task pattern",
    "B6_tiered_memory": "memory store utility, not a task pattern",
    "D4_event_triggers": "event bus, not a task pattern",
    "D6_improvement_loop": "requires trace input, not a task",
}


# ------------------------------------------------------------ harness glue

def _harness_executor(harness) -> Callable[[str, dict], str]:
    """ToolExecutor bound to harness.tools + harness.policy (HITL-safe)."""
    from Agents.Types.Messages import ToolCall

    counter = itertools.count(1)

    def executor(name: str, args: dict) -> str:
        call = ToolCall(name=name, arguments=dict(args or {}),
                        id=f"pat_{next(counter)}")
        try:
            errors = harness.tools.validate(call)
            if errors:
                return "Error: " + "; ".join(errors)
            tool = harness.tools[call.name]
            risk = tool.risk_for(call.arguments)
            decision = harness.policy.check(call.name, call.arguments, risk)
            if not decision.allowed:
                return (f"Permission denied for {call.name} "
                        f"({getattr(risk, 'name', risk)}): "
                        f"{getattr(decision, 'reason', '')}. "
                        "Choose a different approach.")
            out = harness.tools.execute(call, harness.ctx)
            content = getattr(out, "content", None)
            text = content if content is not None else str(out)
            return str(text)[:8000]
        except Exception as exc:
            return f"tool error: {exc}"

    return executor


def _harness_worker(harness, lock: threading.Lock) -> Callable[[Any], str]:
    """WorkerFn/AgentFn: run a subtask on the Harness (serialized via lock)."""

    def work(item: Any) -> str:
        prompt = item if isinstance(item, str) else json.dumps(
            item, ensure_ascii=False, default=str)
        with lock:
            res = harness.run(prompt)
        return str(getattr(res, "text", "") or "")

    return work


def _agent_fn(harness, lock):
    def agent_fn(task: str, feedback: str = "") -> str:
        prompt = task if not feedback else (
            f"TASK: {task}\nFEEDBACK TO ADDRESS:\n{feedback}")
        with lock:
            res = harness.run(prompt)
        return str(getattr(res, "text", "") or "")
    return agent_fn


def _step_fn(harness, lock):
    def step_fn(instruction: str, ctx: dict) -> Any:
        payload = ctx.get("input") if isinstance(ctx, dict) else None
        prompt = instruction
        if payload is not None:
            prompt += "\n\nINPUT:\n" + str(payload)[:4000]
        with lock:
            res = harness.run(prompt)
        return getattr(res, "text", "") or ""
    return step_fn


def _code_runner(harness):
    """CodeRunner: write code to workspace temp file, run via sandbox."""

    def runner(code: str):
        try:
            safe = "".join(c if c.isalnum() or c in "._-" else "_"
                           for c in uuid.uuid4().hex[:8])
            path = Path(harness.workspace) / f".pattern_{safe}.py"
            path.write_text(code, encoding="utf-8")
            py = getattr(getattr(harness.sandbox, "python", None),
                         "__str__", lambda: "python")()
            cmd = f'"{py}" "{path.name}"'
            res = harness.sandbox.run(cmd, timeout=60)
            out = (res.stdout or "") + (("\n" + res.stderr) if res.stderr else "")
            return bool(res.ok), out[:8000]
        except Exception as exc:
            return False, f"runner error: {exc}"

    return runner


def _approver(harness, params: dict):
    auto = bool(params.get("auto_approve", params.get("assume_yes", False)))

    def approve(details: dict) -> bool:
        if auto:
            return True
        try:
            ans = input(
                f"[pattern gate] approve action "
                f"{details.get('action', '')!r}? [y/N] ").strip().lower()
            return ans in ("y", "yes")
        except (EOFError, KeyboardInterrupt):
            return False

    return approve


def _memory_text(harness) -> str:
    try:
        mem = getattr(getattr(harness, "state", None), "memory", None)
        if mem is not None and hasattr(mem, "render"):
            return str(mem.render(limit=10))
    except Exception:
        pass
    return ""


# ------------------------------------------------------------ ctx + result

def _ctx(harness, bp: AgentBlueprint):
    params = dict(bp.pattern_params or {})
    lock = threading.Lock()
    return SimpleNamespace(
        harness=harness, bp=bp, params=params,
        model=harness.model,
        worker=_harness_worker(harness, lock),
        agent_fn=_agent_fn(harness, lock),
        executor=_harness_executor(harness),
        step_fn=_step_fn(harness, lock),
        code_runner=_code_runner(harness),
        approver=_approver(harness, params),
        memory_text=lambda: _memory_text(harness),
    )


def _to_agent_result(pattern_key: str, pr) -> AgentResult:
    out = getattr(pr, "output", None)
    if out is None:
        text = ""
    elif isinstance(out, str):
        text = out
    else:
        try:
            text = json.dumps(out, ensure_ascii=False, default=str)
        except Exception:
            text = str(out)
    steps = getattr(pr, "steps", None) or []
    return AgentResult(
        status="done" if getattr(pr, "success", False) else "failed",
        text=text,
        steps=len(steps),
        trace_summary={
            "pattern": pattern_key,
            "pattern_steps": steps[:100],
            "error": getattr(pr, "error", "") or "",
            "metadata": getattr(pr, "metadata", {}) or {},
        })


# ------------------------------------------------------------ factories
# Each returns (pattern_instance, run_kwargs_dict). run kwargs are merged
# over {"task": task} when calling instance.run(...).

def _f_reflex(ctx):
    from Agents.Agents.DesignPatterns.cognitive import ReflexAgent
    p = ctx.params
    inst = ReflexAgent(ctx.model,
                       system_prompt=p.get("system_prompt")
                       or ctx.bp.system_prompt)
    return inst, {}


def _f_react(ctx):
    from Agents.Agents.DesignPatterns.cognitive import ReActAgent
    p = ctx.params
    inst = ReActAgent(
        ctx.model, tools=ctx.harness.tools.schemas(),
        executor=ctx.executor,
        max_steps=int(p.get("max_steps") or ctx.bp.max_steps or 12))
    return inst, {}


def _f_planner_executor(ctx):
    from Agents.Agents.DesignPatterns.cognitive import PlannerExecutor
    p = ctx.params
    inst = PlannerExecutor(ctx.model,
                           max_steps=int(p.get("max_steps") or 8))
    return inst, {}


def _f_query_decomposition(ctx):
    from Agents.Agents.DesignPatterns.cognitive import QueryDecomposer
    p = ctx.params
    inst = QueryDecomposer(
        ctx.model, max_parts=int(p.get("max_parts", 4)),
        answer_fn=ctx.worker if p.get("agentic", True) else None,
        parallel=bool(p.get("parallel", True)))
    return inst, {}


def _f_reflection(ctx):
    from Agents.Agents.DesignPatterns.cognitive import ReflectionAgent
    p = ctx.params
    inst = ReflectionAgent(ctx.model,
                           max_rounds=int(p.get("max_rounds", 3)),
                           rubric=str(p.get("rubric", "") or ""))
    return inst, {}


def _f_tree_search(ctx):
    from Agents.Agents.DesignPatterns.cognitive import TreeSearchPlanner
    p = ctx.params
    inst = TreeSearchPlanner(
        ctx.model, branches=int(p.get("branches", 3)),
        solve_fn=ctx.worker if p.get("agentic", True) else None)
    return inst, {}


def _f_augmented_llm(ctx):
    from Agents.Agents.DesignPatterns.structural import AugmentedLLM
    p = ctx.params
    inst = AugmentedLLM(
        ctx.model,
        retriever=ctx.worker if p.get("retriever") else None,
        memory=ctx.memory_text if p.get("memory", True) else None,
        system_prompt=str(p.get("system_prompt") or ctx.bp.system_prompt))
    return inst, {}


def _f_tool_selection(ctx):
    from Agents.Agents.DesignPatterns.structural import ToolSelector
    p = ctx.params
    inst = ToolSelector(ctx.harness.tools.schemas(),
                        top_k=int(p.get("top_k", 8)))
    return inst, {}


def _f_code_action(ctx):
    from Agents.Agents.DesignPatterns.structural import CodeActionAgent
    p = ctx.params
    inst = CodeActionAgent(ctx.model, runner=ctx.code_runner,
                           max_attempts=int(p.get("max_attempts", 2)))
    return inst, {}


def _f_chaining(ctx):
    from Agents.Agents.DesignPatterns.collaborative import ChainPipeline
    p = ctx.params
    stages = p.get("stages") or [
        {"name": f"step_{i+1}", "instruction": s}
        for i, s in enumerate(p.get("steps") or [])]
    inst = ChainPipeline(
        ctx.model, stages=stages,
        step_fn=ctx.step_fn if p.get("agentic_stages") else None,
        max_stages=int(p.get("max_stages", 10)))
    return inst, {}


def _f_routing(ctx):
    from Agents.Agents.DesignPatterns.collaborative import IntentRouter
    p = ctx.params
    inst = IntentRouter(
        ctx.model,
        routes=p.get("routes") or {},
        handlers=None,
        default_route=str(p.get("default_route", "default")))
    return inst, {}


def _f_parallelization(ctx):
    from Agents.Agents.DesignPatterns.collaborative import ParallelRunner
    p = ctx.params
    inst = ParallelRunner(ctx.model,
                          max_workers=int(p.get("max_workers", 4)))
    kw = {"mode": str(p.get("mode", "sectioning"))}
    for k in ("n", "samples"):
        if p.get(k) is not None:
            kw[k] = int(p[k])
    if p.get("agentic", True):
        kw["worker"] = ctx.worker
    return inst, kw


def _f_orchestrator_workers(ctx):
    from Agents.Agents.DesignPatterns.collaborative import OrchestratorWorkers
    p = ctx.params
    inst = OrchestratorWorkers(
        ctx.model,
        workers={},
        default_worker=ctx.worker if p.get("agentic", True) else None,
        max_workers=int(p.get("max_workers", 4)))
    return inst, {"max_tasks": int(p.get("max_tasks", 4))}


def _f_debate(ctx):
    from Agents.Agents.DesignPatterns.collaborative import DebatePanel
    p = ctx.params
    inst = DebatePanel(
        ctx.model, critics=int(p.get("critics", 2)),
        max_rounds=int(p.get("max_rounds", 3)),
        agent_fn=ctx.agent_fn if p.get("agentic") else None)
    return inst, {}


def _f_verification_loop(ctx):
    from Agents.Agents.DesignPatterns.operational import VerificationLoop
    p = ctx.params
    inst = VerificationLoop(
        ctx.model,
        rubric=p.get("rubric") or None,
        pass_score=float(p.get("pass_score", 8.0)),
        max_iterations=int(p.get("max_iterations", 3)))
    kw = {}
    if p.get("agentic", True):
        kw["candidate_fn"] = ctx.worker
    return inst, kw


def _f_guardrails(ctx):
    """GuardrailPipeline validates a value — adapt: produce via worker/model,
    then run the pipeline on the produced output."""
    from Agents.Agents.DesignPatterns.operational import GuardrailPipeline
    from Agents.Agents.DesignPatterns._base import PatternResult
    p = ctx.params

    def produce(task: str) -> Any:
        if p.get("agentic", True):
            return ctx.worker(task)
        return call_text(ctx.model,
                         "Produce the best possible answer to the task.",
                         task)

    class _Adapter:
        name = "guardrails"

        def run(self, task: str, **kw):
            candidate = produce(task)
            pipe = GuardrailPipeline(
                input_validators=[], output_validators=[],
                max_input_chars=int(p.get("max_input_chars", 50000)),
                max_output_chars=int(p.get("max_output_chars", 50000)),
                deny_patterns=p.get("deny_patterns"))
            res = pipe.run(candidate)
            return PatternResult(
                success=res.success, output=res.output, steps=res.steps,
                error=res.error, metadata=res.metadata)

    return _Adapter(), {}


def _f_human_checkpoint(ctx):
    """HumanGate is a gate, not a producer — produce via worker, then gate
    delivery of the result."""
    from Agents.Agents.DesignPatterns.operational import HumanGate
    from Agents.Agents.DesignPatterns._base import PatternResult
    p = ctx.params

    class _Adapter:
        name = "human_checkpoint"

        def run(self, task: str, **kw):
            candidate = ctx.worker(task) if p.get("agentic", True) else call_text(
                ctx.model, "Produce the best possible answer to the task.", task)
            gate = HumanGate(
                approver=ctx.approver,
                sensitive_actions=p.get("sensitive_actions"),
                always_ask=bool(p.get("always_ask", False)))
            verdict = gate.run(action=str(task)[:200],
                               details={"output_preview": str(candidate)[:1000]})
            steps = list(getattr(verdict, "steps", []) or [])
            if not getattr(verdict, "success", False):
                return PatternResult(success=False, output=candidate,
                                     steps=steps, error=verdict.error,
                                     metadata={"gate": "rejected"})
            return PatternResult(success=True, output=candidate, steps=steps,
                                 metadata={"gate": "approved"})

    return _Adapter(), {}


def _f_durable_execution(ctx):
    from Agents.Agents.DesignPatterns.operational import DurableRunner
    p = ctx.params
    ws = str(p.get("workspace") or ctx.harness.workspace)
    inst = DurableRunner(
        ws, run_id=p.get("run_id"),
        max_steps=int(p.get("max_steps", 50)),
        max_seconds=float(p.get("max_seconds", 600.0)),
        budget_tokens=int(p.get("budget_tokens", 0)))
    kw = {}
    if p.get("agentic", True):
        kw["step_fn"] = lambda item, hist: ctx.worker(item)
    if p.get("steps"):
        kw["steps_provider"] = list(p["steps"])
    return inst, kw


def _f_model_routing(ctx):
    from Agents.Agents.DesignPatterns.operational import ModelRouter
    p = ctx.params
    inst = ModelRouter(ctx.model, tiers=p.get("tiers"),
                       tier_models={})
    return inst, {"escalate_on_fail": bool(p.get("escalate_on_fail", True))}


FACTORIES: dict[str, Callable] = {
    "A1_reflex_agent": _f_reflex,
    "A2_react": _f_react,
    "A3_planner_executor": _f_planner_executor,
    "A4_query_decomposition": _f_query_decomposition,
    "A5_reflection": _f_reflection,
    "A6_tree_search": _f_tree_search,
    "B1_augmented_llm": _f_augmented_llm,
    "B3_tool_selection": _f_tool_selection,
    "B4_code_action": _f_code_action,
    "C1_chaining": _f_chaining,
    "C2_routing": _f_routing,
    "C3_parallelization": _f_parallelization,
    "C4_orchestrator_workers": _f_orchestrator_workers,
    "C6_debate": _f_debate,
    "D1_verification_loop": _f_verification_loop,
    "D2_guardrails": _f_guardrails,
    "D3_human_checkpoint": _f_human_checkpoint,
    "D5_durable_execution": _f_durable_execution,
    "D7_model_routing": _f_model_routing,
}


def catalog_pattern_keys() -> list[str]:
    return sorted(PATTERN_CATALOG)


def supported_pattern_keys() -> list[str]:
    return sorted(FACTORIES)


def resolve_pattern_key(name: str) -> str:
    """Map a blueprint pattern string to a PATTERN_CATALOG key."""
    key = (name or "").strip()
    if key in FACTORIES:
        return key
    try:
        cls = get_pattern(key)
    except KeyError:
        return ""
    for catalog_key, cls_ in PATTERN_CATALOG.items():
        if cls_ is cls:
            return catalog_key
    return ""


def run_catalog_pattern(harness, bp: AgentBlueprint, task: str) -> AgentResult:
    """Execute a DesignPatterns catalog pattern on top of the Harness."""
    key = resolve_pattern_key(bp.pattern)
    if not key:
        if key == "" and (bp.pattern or "") in UNSUPPORTED_PATTERNS:
            reason = UNSUPPORTED_PATTERNS[bp.pattern]
            return AgentResult(status="failed",
                               text=f"pattern {bp.pattern!r} unsupported: {reason}")
        cls = None
        try:
            cls = get_pattern(bp.pattern)
        except KeyError:
            pass
        if cls is not None:
            for catalog_key in PATTERN_CATALOG:
                if PATTERN_CATALOG[catalog_key] is cls:
                    if catalog_key in UNSUPPORTED_PATTERNS:
                        return AgentResult(
                            status="failed",
                            text=f"pattern {catalog_key!r} unsupported: "
                                 f"{UNSUPPORTED_PATTERNS[catalog_key]}")
        return AgentResult(status="failed",
                           text=f"unknown pattern {bp.pattern!r}; "
                                f"supported: {supported_pattern_keys()}")
    if key in UNSUPPORTED_PATTERNS:
        return AgentResult(status="failed",
                           text=f"pattern {key!r} unsupported: "
                                f"{UNSUPPORTED_PATTERNS[key]}")

    factory = FACTORIES[key]
    ctx = _ctx(harness, bp)
    try:
        inst, kw = factory(ctx)
        result = inst.run(task, **kw)
    except Exception as exc:
        return AgentResult(status="failed",
                           text=f"pattern {key} error: {exc}")
    agent_result = _to_agent_result(key, result)
    agent_result.trace_summary.setdefault("blueprint", bp.name)
    return agent_result
