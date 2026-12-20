from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider


class AgentModeSelector:
    """P2-06 Agent Modes by Model Personality — route task to a persona/mode."""

    name = "agent_modes"

    MODES = {
        "coder": "precise, minimal, code-first",
        "researcher": "thorough, cites sources, explores",
        "reviewer": "critical, finds flaws, terse",
        "writer": "clear, structured, audience-aware",
        "operator": "action-oriented, verifies results",
    }

    def __init__(self, model: ModelProvider):
        self.model = model

    def select_mode(self, task: str) -> str:
        try:
            data = call_json(self.model,
                             "Pick the best agent mode. Respond JSON {\"mode\": \"...\"}.",
                             f"TASK: {task}\nMODES: {list(self.MODES)}")
            mode = str(data.get("mode", "")).lower()
            return mode if mode in self.MODES else "operator"
        except Exception:
            return "operator"

    def run(self, task: str, **kw: Any) -> PatternResult:
        mode = self.select_mode(task)
        prompt = (f"You are in '{mode}' mode ({self.MODES[mode]}). "
                  "Complete the task.")
        try:
            out = call_text(self.model, prompt, task)
            return PatternResult(success=True, output=out,
                                 metadata={"mode": mode},
                                 steps=[{"kind": "mode", "mode": mode, "ts": now_ms()}])
        except Exception as exc:
            return PatternResult(success=False, error=str(exc))


class DualLLMPipeline:
    """P2-64 Dual LLM — fast model drafts, strong model refines/verifies."""

    name = "dual_llm"

    def __init__(self, fast: ModelProvider, strong: ModelProvider):
        self.fast = fast
        self.strong = strong

    def run(self, task: str, **kw: Any) -> PatternResult:
        try:
            draft = call_text(self.fast, "Draft a complete answer.", task)
            final = call_text(self.strong,
                              "Improve this draft: fix errors, tighten, keep facts.",
                              f"TASK: {task}\nDRAFT:\n{draft[:8000]}")
            return PatternResult(success=True, output=final,
                                 steps=[{"kind": "draft", "ts": now_ms()},
                                        {"kind": "refine", "ts": now_ms()}])
        except Exception as exc:
            return PatternResult(success=False, error=str(exc))


class TalkerReasoner:
    """P2-66 Dual-Speed Realtime — talker gives instant ack, reasoner works."""

    name = "talker_reasoner"

    def __init__(self, talker: ModelProvider, reasoner: ModelProvider):
        self.talker = talker
        self.reasoner = reasoner

    def run(self, task: str, **kw: Any) -> PatternResult:
        steps = []
        try:
            ack = call_text(self.talker,
                            "Give a one-sentence acknowledgement of the request.",
                            task)
            steps.append({"kind": "ack", "text": ack[:200], "ts": now_ms()})
            out = call_text(self.reasoner,
                            "Solve the task thoroughly and correctly.", task)
            steps.append({"kind": "reason", "ts": now_ms()})
            return PatternResult(success=True,
                                 output={"ack": ack, "answer": out}, steps=steps)
        except Exception as exc:
            return PatternResult(success=False, error=str(exc), steps=steps)


class OracleWorker:
    """P2-124 Oracle & Worker — oracle plans/validates, workers execute parts."""

    name = "oracle_worker"

    PLAN = "Decompose into subtasks. JSON {\"subtasks\":[{\"id\":1,\"task\":\"...\"}]}"

    def __init__(self, oracle: ModelProvider,
                 worker: ModelProvider | Callable[[str], Any]):
        self.oracle = oracle
        self.worker = worker

    def run(self, task: str, **kw: Any) -> PatternResult:
        steps = []
        try:
            data = call_json(self.oracle, self.PLAN, task)
            subs = data.get("subtasks") if isinstance(data, dict) else data
            if not isinstance(subs, list) or not subs:
                return PatternResult(success=False, error="no subtasks")
            results = []
            for s in subs[:6]:
                t = str(s.get("task", s)) if isinstance(s, dict) else str(s)
                try:
                    if callable(self.worker):
                        r = self.worker(t)
                    else:
                        r = call_text(self.worker, "Complete this subtask.", t)
                except Exception as exc:
                    r = {"error": str(exc)}
                results.append({"task": t, "result": r})
                steps.append({"kind": "worker", "task": t[:80], "ts": now_ms()})
            final = call_text(self.oracle,
                              "Merge worker results into the final answer; fix conflicts.",
                              f"TASK: {task}\nRESULTS:\n{json.dumps(results, ensure_ascii=False, default=str)[:10000]}")
            return PatternResult(success=True, output=final, steps=steps,
                                 metadata={"results": results})
        except Exception as exc:
            return PatternResult(success=False, error=str(exc), steps=steps)


class MultiModelOrchestrator:
    """P2-116 Multi-Model Orchestration — route subtasks across model pool."""

    name = "multi_model_orchestration"

    def __init__(self, models: dict[str, ModelProvider],
                 router: Callable[[str], str] | None = None):
        self.models = models
        self.router = router or (lambda t: "default")

    def run(self, task: str, subtasks: list[str] | None = None, **kw: Any) -> PatternResult:
        steps = []
        tasks = subtasks or [task]
        results = []
        for t in tasks[:8]:
            key = self.router(t)
            model = self.models.get(key) or next(iter(self.models.values()))
            try:
                out = call_text(model, "Complete this subtask precisely.", t)
                ok = True
            except Exception as exc:
                out, ok = str(exc), False
            results.append({"task": t, "model": getattr(model, "name", key),
                            "ok": ok, "result": out})
            steps.append({"kind": "model_call", "model": getattr(model, "name", key),
                          "ok": ok, "ts": now_ms()})
        return PatternResult(success=all(r["ok"] for r in results),
                             output=results, steps=steps)


class FailoverModelChain:
    """P2-79 Failover-Aware Model Fallback — ordered model chain on failure."""

    name = "failover_fallback"

    def __init__(self, models: list[ModelProvider]):
        self.models = models

    def run(self, task: str, system: str = "", **kw: Any) -> PatternResult:
        steps = []
        last = ""
        for m in self.models:
            try:
                out = call_text(m, system or "Answer accurately.", task)
                steps.append({"kind": "success", "model": getattr(m, "name", "?"),
                              "ts": now_ms()})
                return PatternResult(success=True, output=out, steps=steps,
                                     metadata={"model": getattr(m, "name", "?")})
            except Exception as exc:
                last = str(exc)
                steps.append({"kind": "failover", "model": getattr(m, "name", "?"),
                              "error": last[:200], "ts": now_ms()})
        return PatternResult(success=False, error=last, steps=steps)


class ProgressiveAutonomy:
    """P2-138 Progressive Autonomy — escalate permissions as trust builds."""

    name = "progressive_autonomy"

    def __init__(self, levels: list[str] | None = None):
        self.levels = levels or ["observe", "suggest", "act", "autonomous"]
        self._level = 0
        self._successes = 0

    @property
    def level(self) -> str:
        return self.levels[min(self._level, len(self.levels) - 1)]

    def record_outcome(self, ok: bool) -> str:
        if ok:
            self._successes += 1
            if self._successes >= 3 and self._level < len(self.levels) - 1:
                self._level += 1
                self._successes = 0
        else:
            self._level = max(0, self._level - 1)
            self._successes = 0
        return self.level

    def allowed(self, action_risk: str) -> bool:
        risk_order = ["observe", "suggest", "act", "autonomous"]
        try:
            return risk_order.index(action_risk) <= risk_order.index(self.level)
        except ValueError:
            return action_risk == "observe"

    def run(self, task: str, **kw: Any) -> PatternResult:
        return PatternResult(success=True, output={"level": self.level,
                                                    "successes": self._successes})


class InitializerMaintainer:
    """P2-93 Initializer-Maintainer — one agent scaffolds, another iterates."""

    name = "initializer_maintainer"

    def __init__(self, initializer: ModelProvider, maintainer: ModelProvider):
        self.initializer = initializer
        self.maintainer = maintainer

    def run(self, spec: str, feedback: str = "", **kw: Any) -> PatternResult:
        steps = []
        try:
            if not feedback:
                out = call_text(self.initializer,
                                "Produce the initial complete implementation from the spec.",
                                spec)
                steps.append({"kind": "initialize", "ts": now_ms()})
            else:
                out = call_text(self.maintainer,
                                "Revise the implementation per the feedback. Output only the artifact.",
                                f"SPEC: {spec}\nFEEDBACK: {feedback}")
                steps.append({"kind": "maintain", "ts": now_ms()})
            return PatternResult(success=True, output=out, steps=steps)
        except Exception as exc:
            return PatternResult(success=False, error=str(exc), steps=steps)
