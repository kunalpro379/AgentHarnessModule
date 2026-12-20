from __future__ import annotations

from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import PatternResult, now_ms

Approver = Callable[[dict[str, Any]], bool]


class HumanGate:
    """D3 Human checkpoint — pause before sensitive/irreversible actions."""

    name = "human_checkpoint"

    def __init__(self, approver: Approver,
                 sensitive_actions: set[str] | None = None,
                 always_ask: bool = False):
        self.approver = approver
        self.sensitive_actions = {a.lower() for a in
                                  (sensitive_actions or
                                   {"delete", "pay", "send", "publish", "deploy",
                                    "write_file", "shell", "exec"})}
        self.always_ask = always_ask

    def requires_approval(self, action: str | None = None,
                          risk: str = "") -> bool:
        if self.always_ask:
            return True
        hay = f"{action or ''} {risk or ''}".lower()
        return any(s in hay for s in self.sensitive_actions)

    def gate(self, action: str, details: dict[str, Any] | None = None,
             risk: str = "") -> PatternResult:
        needs = self.requires_approval(action, risk)
        rec = {"kind": "checkpoint", "action": action, "requires": needs,
               "ts": now_ms()}
        if not needs:
            rec["decision"] = "auto"
            return PatternResult(success=True, output={"approved": True,
                                                       "auto": True},
                                 steps=[rec])
        try:
            approved = bool(self.approver({"action": action,
                                           "details": details or {},
                                           "risk": risk}))
        except Exception as exc:
            return PatternResult(success=False,
                                 error=f"approver failed: {exc}", steps=[rec])
        rec["decision"] = "approved" if approved else "denied"
        return PatternResult(success=approved,
                             output={"approved": approved, "auto": False},
                             steps=[rec],
                             error="" if approved else "human denied the action")

    def run(self, action: str = "", details: dict[str, Any] | None = None,
            risk: str = "", **kwargs: Any) -> PatternResult:
        return self.gate(action or str(kwargs.get("task", "")), details, risk)

    def wrap(self, fn: Callable[..., Any], action: str,
             risk_fn: Callable[..., str] | None = None):
        def _wrapped(*args, **kwargs):
            risk = risk_fn(*args, **kwargs) if risk_fn else ""
            verdict = self.gate(action, {"args": str(args)[:500],
                                         "kwargs": str(kwargs)[:500]}, risk)
            if not verdict.success:
                raise PermissionError(verdict.error or "action not approved")
            return fn(*args, **kwargs)
        return _wrapped
