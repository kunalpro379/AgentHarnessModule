"""ToolGate: the enforcement point that keeps the agent on its flow and out of loops.

It sits in front of the final ToolRegistry.execute and, for every call, decides: run it, answer from cache, or refuse with
an instruction the agent can follow. Refusals are plain text results (never exceptions), so the model reads them and
changes course. Counters and the step timeline feed the live flow panel in the chat.
"""
from __future__ import annotations

import fnmatch
import json
import threading
from typing import Any, Callable, Dict, List, Optional

from Agents.Controls.policy import RunPolicy
from Agents.Tools.BaseTool import ToolOutput

Emit = Callable[[str, Dict[str, Any]], None]


def _match(name: str, patterns: List[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


class ToolGate:
    def __init__(self, policy: RunPolicy, emit: Optional[Emit] = None) -> None:
        self.p, self.emit = policy, emit
        pre = policy.presets
        self.infra: List[str] = list(pre.get("infra_tools", []))
        self.delegation: List[str] = list(pre.get("delegation_tools", []))
        self.web: List[str] = list(pre.get("web_tools", []))
        self.browser: List[str] = list(pre.get("browser_tools", []))
        self.limits = policy.thinking
        self.lock = threading.Lock()
        self.calls = self.blocked = self.deduped = self.successes = 0
        self.cache: Dict[str, ToolOutput] = {}
        self.counts: Dict[str, int] = {}
        self.done: set[str] = set()
        self.refusals: List[Dict[str, str]] = []

    # ------------------------------------------------------------------ static decisions
    def is_infra(self, name: str) -> bool:
        return _match(name, self.infra)

    def removed_by_switches(self, name: str) -> Optional[str]:
        if _match(name, self.web) and not self.p.web_enabled:
            return "internet search is switched off"
        if _match(name, self.browser) and not self.p.browser_enabled:
            return "browser automation is switched off"
        if _match(name, self.delegation) and not self.limits.get("allow_delegation") and not _match(name, self.p.flow.patterns()):
            return f"sub-agents are not used at {self.limits['label']} thinking"
        return None

    def not_in_flow(self, name: str) -> bool:
        """True when strict flow mode forbids this tool (it is neither bookkeeping nor part of the flow).

        Internet and browser tools the user explicitly switched on (and the flow permits via allow_web/allow_browser)
        are part of every flow: the switch is the user's decision, the flow only orders the business steps."""
        if not self.p.enforce_flow or self.is_infra(name):
            return False
        if _match(name, self.web) and self.p.web_enabled:
            return False
        if _match(name, self.browser) and self.p.browser_enabled:
            return False
        return not self.p.flow.allows(name)

    # ------------------------------------------------------------------ per call
    def before(self, name: str, args: Dict[str, Any], is_read: bool) -> Optional[ToolOutput]:
        with self.lock:
            off = self.removed_by_switches(name)
            if off:
                return self._refuse(name, f"'{name}' is unavailable because {off}. Continue without it and say what could not be checked.")
            if self.is_infra(name):
                return None
            if self.not_in_flow(name):
                allowed = ", ".join(self._flow_tools()[:10])
                return self._refuse(name, f"'{name}' is not part of the {self.p.flow.label} flow, which the user locked for this message. "
                                          f"Use only: {allowed}.")
            if self.p.enforce_flow and self.p.flow.ordered:
                miss = self._unmet_before(name)
                if miss:
                    s = miss[0]
                    return self._refuse(name, f"The {self.p.flow.label} flow needs the step '{s.label}' first. Call one of: "
                                              f"{', '.join(s.tools[:6])}." + (f" {s.hint}" if s.hint else ""))
            key = name + "|" + json.dumps(args, sort_keys=True, default=str)[:600]
            if is_read and key in self.cache and self.counts.get(key, 0) >= int(self.limits["max_identical_calls"]):
                self.deduped += 1
                prev = self.cache[key]
                self._progress()
                return ToolOutput("[You already ran this exact call; here is the same result again. Use it and move on, do not call it again.]\n"
                                  + prev.content, is_error=prev.is_error, kind=prev.kind, data=prev.data)
            if self.calls >= int(self.limits["max_tool_calls"]):
                return self._refuse(name, f"The tool budget for {self.limits['label']} thinking ({self.limits['max_tool_calls']} calls) is spent. "
                                          "Write your final answer now using the results you already have.")
        return None

    def after(self, name: str, args: Dict[str, Any], out: ToolOutput, is_read: bool) -> ToolOutput:
        with self.lock:
            if self.is_infra(name):
                return out
            self.calls += 1
            key = name + "|" + json.dumps(args, sort_keys=True, default=str)[:600]
            self.counts[key] = self.counts.get(key, 0) + 1
            if not out.is_error:
                self.successes += 1
                if is_read:
                    self.cache[key] = out
                idx = self.p.flow.step_of(name)
                if idx is not None:
                    self.done.add(self.p.flow.steps[idx].id)
            left = int(self.limits["max_tool_calls"]) - self.calls
            if left == 1:
                out = ToolOutput(out.content + "\n\n[One tool call left in this thinking budget. Answer next unless it is essential.]",
                                 is_error=out.is_error, kind=out.kind, data=out.data)
            self._progress()
        return out

    # ------------------------------------------------------------------ helpers
    def _flow_tools(self) -> List[str]:
        return [p for p in self.p.flow.patterns()]

    def _unmet_before(self, name: str):
        idx = self.p.flow.step_of(name)
        if idx is None:
            return []
        return [s for s in self.p.flow.steps[:idx] if s.required and s.id not in self.done]

    def _refuse(self, name: str, message: str) -> ToolOutput:
        self.blocked += 1
        self.refusals.append({"tool": name, "reason": message})
        if self.emit:
            self.emit("flow_blocked", {"tool": name, "reason": message})
        self._progress()
        return ToolOutput("REFUSED: " + message, is_error=True)

    def steps_view(self) -> List[Dict[str, Any]]:
        out = []
        for s in self.p.flow.steps:
            out.append({"id": s.id, "label": s.label, "required": s.required, "status": "done" if s.id in self.done else "pending"})
        return out

    def summary(self) -> Dict[str, Any]:
        return {"tool_calls": self.calls, "max_tool_calls": int(self.limits["max_tool_calls"]), "blocked": self.blocked,
                "repeated_calls_served_from_cache": self.deduped, "successful_calls": self.successes, "steps": self.steps_view(),
                "refusals": self.refusals[-5:]}

    def _progress(self) -> None:
        if self.emit:
            self.emit("flow_progress", {**self.summary(), "flow": self.p.flow.id, "label": self.p.flow.label})
