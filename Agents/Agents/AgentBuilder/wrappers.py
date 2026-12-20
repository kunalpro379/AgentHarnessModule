"""Harness-backed orchestration wrappers for AgentBlueprint.pattern.

Each wrapper has signature ``fn(harness, task, params, model) -> AgentResult``
and treats ``harness.run(task)`` as the atomic agentic step — memory, hooks,
telemetry, HITL and sandbox all stay inside the Harness.
"""
from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any, Callable

from Agents.Agents.AgentResult import AgentResult
from Agents.Agents.DesignPatterns._base import call_json, call_text

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness
    from Agents.LLM.Model import ModelProvider

Wrapper = Callable[["Harness", str, dict[str, Any], "ModelProvider"], AgentResult]


def _result(text: str, *, status: str = "done", steps: int = 0,
            metadata: dict[str, Any] | None = None) -> AgentResult:
    return AgentResult(status=status, text=text or "", steps=steps,
                       trace_summary={"wrapper": True, **(metadata or {})})


def _run(harness: "Harness", task: str) -> AgentResult:
    res = harness.run(task)
    return res if isinstance(res, AgentResult) else _result(str(res))


# ---------------------------------------------------------------- wrappers

def verification_loop(harness, task, params, model) -> AgentResult:
    rounds = max(1, min(5, int(params.get("max_rounds", params.get("rounds", 2)))))
    task_text = task
    last: AgentResult | None = None
    history: list[dict[str, Any]] = []
    for i in range(rounds):
        last = _run(harness, task_text)
        verdict_raw = call_json(
            model,
            "You are a strict verifier. Reply ONLY with JSON "
            '{"pass": true|false, "feedback": "what to fix"}.',
            f"Task:\n{task}\n\nOutput:\n{last.text}",
        )
        verdict = verdict_raw if isinstance(verdict_raw, dict) else {}
        history.append({"round": i + 1, "pass": bool(verdict.get("pass"))})
        if verdict.get("pass"):
            break
        feedback = str(verdict.get("feedback") or "").strip()
        if feedback:
            task_text = f"{task}\n\nPrevious attempt feedback: {feedback}"
    if last is None:
        return _result("", status="failed")
    last.trace_summary = {**(last.trace_summary or {}),
                          "verification": history}
    return last


def guardrails(harness, task, params, model) -> AgentResult:
    res = _run(harness, task)
    patterns = [str(p) for p in (params.get("deny_patterns") or [])]
    max_chars = int(params.get("max_output_chars", 0) or 0)
    text = res.text or ""
    for pat in patterns:
        if re.search(pat, text, flags=re.IGNORECASE | re.DOTALL):
            return _result(
                f"guardrail blocked output matching /{pat}/",
                status="failed", steps=res.steps,
                metadata={"guardrail": pat})
    if max_chars and len(text) > max_chars:
        text = text[:max_chars] + "\n[... truncated by guardrail]"
        res.text = text
    return res


def human_checkpoint(harness, task, params, model) -> AgentResult:
    res = _run(harness, task)
    if params.get("auto_approve"):
        return res
    prompt = params.get(
        "prompt",
        f"Agent finished. Approve result? [y/N] ({res.steps} steps)")
    try:
        ans = input(prompt + " ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        ans = ""
    if ans not in ("y", "yes"):
        return _result("human checkpoint rejected the result",
                       status="failed", steps=res.steps)
    return res


def chaining(harness, task, params, model) -> AgentResult:
    steps = [str(s) for s in (params.get("steps") or []) if str(s).strip()]
    if not steps:
        return _run(harness, task)
    context = task
    last: AgentResult | None = None
    for i, step in enumerate(steps):
        prompt = f"{context}\n\nStep {i + 1}/{len(steps)}: {step}"
        last = _run(harness, prompt)
        if last.status not in ("done", "completed"):
            return last
        context = f"{task}\n\nProgress so far:\n{last.text}"
    return last or _result("", status="failed")


def routing(harness, task, params, model) -> AgentResult:
    routes = params.get("routes") or {}
    if not isinstance(routes, dict) or not routes:
        return _run(harness, task)
    keys = list(routes.keys())
    choice_raw = call_json(
        model,
        "You are a router. Pick exactly one route key for the task. "
        'Reply ONLY with JSON {"route": "<key>"}.',
        f"Routes: {json.dumps({k: str(v)[:160] for k, v in routes.items()})}\n\n"
        f"Task: {task}",
    )
    key = str((choice_raw or {}).get("route", "")).strip()
    if key not in routes:
        key = keys[0]
    template = str(routes[key])
    routed_task = template.replace("{task}", task).replace("{route}", key)
    res = _run(harness, routed_task)
    res.trace_summary = {**(res.trace_summary or {}), "route": key}
    return res


def parallelization(harness, task, params, model) -> AgentResult:
    subtasks = [str(s) for s in (params.get("subtasks") or []) if str(s).strip()]
    if not subtasks:
        return _run(harness, task)
    parts: list[str] = []
    total_steps = 0
    for i, sub in enumerate(subtasks):
        res = _run(harness, f"{task}\n\nSubtask {i + 1}/{len(subtasks)}: {sub}")
        total_steps += res.steps
        parts.append(f"## Subtask {i + 1}: {sub}\n{res.text}")
        if res.status not in ("done", "completed"):
            return _result("\n\n".join(parts), status="failed",
                           steps=total_steps,
                           metadata={"failed_subtask": i + 1})
    return _result("\n\n".join(parts), steps=total_steps,
                   metadata={"subtasks": len(subtasks)})


WRAPPERS: dict[str, Wrapper] = {
    "verification_loop": verification_loop,
    "verify": verification_loop,
    "guardrails": guardrails,
    "human_checkpoint": human_checkpoint,
    "checkpoint": human_checkpoint,
    "chaining": chaining,
    "chain": chaining,
    "routing": routing,
    "route": routing,
    "parallelization": parallelization,
    "parallel": parallelization,
}

WRAPPER_KEYS = set(WRAPPERS)


def normalize_pattern(name: str) -> str:
    key = (name or "").strip().lower()
    # accept catalog-style ids like D1_verification_loop / verification-loop
    for suffix in ("_", "-"):
        if suffix in key:
            tail = key.rsplit(suffix, 1)[-1]
            if tail in WRAPPERS:
                return tail
    return key if key in WRAPPERS else ""


def apply(harness: "Harness", task: str, pattern: str,
          params: dict[str, Any], model: "ModelProvider",
          warnings: list[str] | None = None) -> AgentResult:
    key = normalize_pattern(pattern)
    if not key:
        if warnings is not None and pattern:
            warnings.append(
                f"pattern {pattern!r} has no harness wrapper; running plain")
        return _run(harness, task)
    try:
        return WRAPPERS[key](harness, task, params or {}, model)
    except Exception as exc:
        if warnings is not None:
            warnings.append(f"pattern {key!r} failed ({exc}); running plain")
        return _run(harness, task)


def call_text_safe(model: "ModelProvider", system: str, user: str) -> str:
    return call_text(model, system, user)
