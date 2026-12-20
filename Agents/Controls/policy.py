"""RunPolicy: the user's controls resolved against what the platform actually allows for this user right now.

Every downgrade (a flow the user may not use, web switched on but Firecrawl is down) is recorded as a notice and shown
in the chat, so the UI never claims something is on when it is not.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional

from Agents.Controls.capabilities import Availability, probe_browser, probe_web
from Agents.Controls.flows import FLOWS, FlowRegistry, FlowSpec, is_granted
from Agents.Controls.presets import load_presets
from Agents.Controls.schema import RunControls

GENERAL_FLOW = "general"


@dataclass
class RunPolicy:
    controls: RunControls
    flow: FlowSpec
    thinking: Dict[str, Any]
    accuracy: Dict[str, Any]
    kb: Dict[str, Any]
    web: Dict[str, Any]
    browser: Dict[str, Any]
    notices: List[str] = field(default_factory=list)
    presets: Dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ enforcement inputs
    @property
    def enforce_flow(self) -> bool:
        return self.controls.strict_flow and not self.flow.allow_all

    @property
    def web_enabled(self) -> bool:
        return bool(self.web["enabled"])

    @property
    def browser_enabled(self) -> bool:
        return bool(self.browser["enabled"])

    def retrieval_top_k(self, base: int) -> int:
        return max(1, int(base) + int(self.accuracy.get("top_k_delta", 0)) + int(self.kb.get("top_k_delta", 0)))

    @property
    def min_relative_score(self) -> Optional[float]:
        v = float(self.kb.get("min_relative_score", 0) or 0)
        return v or None

    # ------------------------------------------------------------------ prompt
    def directive(self) -> str:
        t, f = self.thinking, self.flow
        lines = ["=== RUN CONTROLS (chosen by the user for this message; follow them exactly) ==="]
        lines.append(f"Flow: {f.label}" + (" [locked: use only this flow's tools, in this order]" if self.enforce_flow and f.ordered
                                           else " [locked: use only this flow's tools]" if self.enforce_flow else " [guidance]"))
        lines.append(f.directive.strip())
        if f.steps:
            lines.append("Steps: " + " -> ".join(f"{i + 1}) {s.label}" + ("" if s.required else " (optional)") for i, s in enumerate(f.steps)))
        lines.append(f"Thinking: {t['label']}. You have at most {t['max_tool_calls']} tool calls and {t['max_steps']} reasoning steps. "
                     "Plan briefly, then act." + (" Write a short plan with update_plan before your first tool call." if t.get("plan_first") else "")
                     + (" Before answering, re-check each figure against the tool results it came from." if t.get("verify") else ""))
        if self.web_enabled:
            lines.append("Internet: ON. web_search and fetch_url run on a local Firecrawl. Use them only when the knowledge base and data "
                         "cannot answer; cite the URL for anything taken from the web.")
        else:
            lines.append("Internet: OFF. Do not try to reach the web. If the answer is not in the knowledge base or the data, say so.")
        if self.browser_enabled:
            lines.append("Browser automation: ON (agent-browser). Use browse_web only for pages that need interaction; prefer fetch_url for reading.")
        else:
            lines.append("Browser automation: OFF.")
        lines.append(f"Accuracy: {self.accuracy['label']}. " + " ".join(self.accuracy.get("rules", [])))
        lines.append(f"Knowledge relevance: {self.kb['label']} ({self.kb['description']})")
        lines.append("Never call a tool twice with the same arguments: reuse its result. If a tool is refused, follow the instruction in the "
                     "refusal; do not try to get around it. When the tool budget is spent, answer with what you have.")
        lines.append("Stay on the user's goal: every tool call must serve the question asked. If a path stops producing new "
                     "information, change approach or finish with what you have — do not wander.")
        lines.append("=== END RUN CONTROLS ===")
        return "\n".join(lines)

    # ------------------------------------------------------------------ reply post-processing
    def finalize_reply(self, text: str, *, citations: int, tool_successes: int, finish_status: str, gate_summary: Dict[str, Any]) -> str:
        out = text or ""
        status = (finish_status or "").lower()
        if status in ("max_steps", "loop_detected", "limit_reached") or out.strip().lower() in ("step budget exhausted", ""):
            done = gate_summary.get("tool_calls", 0)
            if out.strip() and out.strip().lower() != "step budget exhausted":
                # The wrap-up call produced a real synthesis — keep it and just note the stop.
                out = (out.rstrip() +
                       f"\n\n_Stopped at the {self.thinking['label']} thinking budget ({done} tool call(s)) — "
                       "the summary above covers what was found. Raise Thinking in the controls to "
                       "continue deeper, or ask a narrower question._")
            else:
                out = (f"I used the full {self.thinking['label']} thinking budget ({done} tool call(s)) before finishing. "
                       "Raise Thinking in the controls to let me continue, or ask a narrower question.")
        has_evidence = citations > 0 or tool_successes > 0
        if self.accuracy.get("evidence_required") and not has_evidence and out:
            if self.accuracy.get("refuse_without_evidence"):
                out = ("I could not find supporting evidence in the knowledge base or the data for this, so I am not answering it from "
                       "general knowledge (Accuracy is set to Strict).")
            else:
                out += "\n\n_Note: no supporting source or tool result was found for this answer (Accuracy: High)._"
        return out

    # ------------------------------------------------------------------ what the UI shows
    def public(self) -> Dict[str, Any]:
        f, t = self.flow, self.thinking
        return {
            "flow": {"id": f.id, "label": f.label, "locked": self.enforce_flow, "ordered": bool(f.ordered and self.enforce_flow),
                     "steps": [{"id": s.id, "label": s.label, "required": s.required, "status": "pending"} for s in f.steps]},
            "thinking": {"level": self.controls.thinking, "label": t["label"], "max_steps": t["max_steps"], "max_tool_calls": t["max_tool_calls"],
                         "reasoning_effort": t.get("reasoning_effort")},
            "web": self.web, "browser": self.browser,
            "accuracy": {"level": self.controls.accuracy, "label": self.accuracy["label"]},
            "kb_relevance": {"level": self.controls.kb_relevance, "label": self.kb["label"]},
            "notices": list(self.notices),
        }


def _switch(requested: bool, allowed_by_flow: bool, avail: Availability, notices: List[str], what: str, flow_label: str) -> Dict[str, Any]:
    enabled, reason = False, ""
    if requested:
        if not allowed_by_flow:
            reason = f"The {flow_label} flow does not use {what}."
        elif not avail.available:
            reason = avail.reason
        else:
            enabled = True
        if not enabled and reason:
            notices.append(f"{what[0].upper() + what[1:]} is off: {reason}")
    return {"requested": requested, "enabled": enabled, "reason": reason, "engine": avail.engine}


def resolve_policy(raw_controls: Mapping[str, Any] | None, *, capabilities: Optional[Iterable[str]], platform_scope: bool,
                   registry: FlowRegistry = FLOWS) -> RunPolicy:
    presets = load_presets()
    controls, notices = RunControls.parse(raw_controls, registry.ids())
    flow = registry.get(controls.flow) or registry.get(GENERAL_FLOW)
    if flow is None:
        raise RuntimeError("no flows are registered; call Usecases.Flows.register_all_flows() at startup")
    if not is_granted(capabilities, platform_scope, flow.requires):
        notices.append(f"Your role or plan does not include the {flow.label} flow; using the general flow.")
        flow = registry.get(GENERAL_FLOW) or flow
        controls = controls.model_copy(update={"flow": flow.id})
    caps = list(capabilities) if capabilities is not None else None
    web = _switch(controls.web, flow.allow_web, probe_web(caps, platform_scope), notices, "internet search", flow.label)
    browser = _switch(controls.browser, flow.allow_browser, probe_browser(caps, platform_scope), notices, "browser automation", flow.label)
    return RunPolicy(controls=controls, flow=flow, thinking=presets["thinking"][controls.thinking],
                     accuracy=presets["accuracy"][controls.accuracy], kb=presets["kb_relevance"][controls.kb_relevance],
                     web=web, browser=browser, notices=notices, presets=presets)


def describe_controls(*, capabilities: Optional[Iterable[str]], platform_scope: bool, registry: FlowRegistry = FLOWS) -> Dict[str, Any]:
    """Everything the chat UI needs to draw the controls: options, which are available to this user, and why not."""
    presets = load_presets()
    caps = list(capabilities) if capabilities is not None else None
    web, browser = probe_web(caps, platform_scope), probe_browser(caps, platform_scope)
    flows = []
    for f in registry.all():
        ok = is_granted(caps, platform_scope, f.requires)
        flows.append({"id": f.id, "label": f.label, "description": f.description, "icon": f.icon, "available": ok,
                      "reason": "" if ok else "Not included in your role or plan.", "ordered": f.ordered, "allow_web": f.allow_web,
                      "allow_browser": f.allow_browser, "steps": [{"id": s.id, "label": s.label, "required": s.required} for s in f.steps]})
    pick = lambda table, *keys: [{"id": k, **{x: v[x] for x in keys if x in v}} for k, v in table.items()]       # noqa: E731
    return {
        "flows": flows,
        "thinking": pick(presets["thinking"], "label", "description", "max_steps", "max_tool_calls"),
        "accuracy": pick(presets["accuracy"], "label", "description"),
        "kb_relevance": pick(presets["kb_relevance"], "label", "description"),
        "web": web.as_dict(), "browser": browser.as_dict(),
        "defaults": presets["defaults"],
    }
