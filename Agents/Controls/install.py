"""Attach a RunPolicy to a built Harness: budgets, tool removal and the gate. Called once per turn, after build_harness,
because the harness adds its own tools (memory, skills, documents, background tasks) after the partner registry is made."""
from __future__ import annotations

import fnmatch
from typing import Any, Callable, Dict, Optional

from Agents.Controls.guard import ToolGate
from Agents.Controls.policy import RunPolicy

Emit = Callable[[str, Dict[str, Any]], None]


def _is_read(tool: Any, args: Dict[str, Any]) -> bool:
    try:
        return int(tool.risk_for(args)) == 0
    except Exception:
        return False


def install_controls(harness: Any, policy: RunPolicy, emit: Optional[Emit] = None) -> ToolGate:
    gate = ToolGate(policy, emit)
    cfg, t = harness.config, policy.thinking

    # 1. Loop budgets. The harness runs unbounded when max_steps is None, which is how agents get stuck.
    cfg.max_steps = int(t["max_steps"])
    cfg.max_loop_recoveries = int(t["max_loop_recoveries"])

    # 2. Remove tools the user's switches or the locked flow forbid, so the model never sees them in its tool list.
    reg = harness.tools
    for name in list(reg.names):
        if gate.removed_by_switches(name) or gate.not_in_flow(name):
            reg.discard(name)

    # 3. Gate every remaining call (catches anything that slips through, enforces order, budget and de-duplication).
    original = reg.execute

    def guarded(call: Any, ctx: Any = None) -> Any:
        tool = reg._tools.get(call.name)
        args = dict(call.arguments or {}) if isinstance(call.arguments, dict) else {}
        read = bool(tool) and _is_read(tool, args)
        refusal = gate.before(call.name, args, read)
        if refusal is not None:
            return refusal
        return gate.after(call.name, args, original(call, ctx), read)

    reg.execute = guarded                                  # instance attribute wins over the class method

    # 4. Reasoning effort, only for providers known to accept it (a shared model is re-set every turn).
    model = getattr(harness, "model", None)
    payload = getattr(model, "extra_payload", None)
    if isinstance(payload, dict) and getattr(model, "name", "") in policy.presets.get("effort_providers", []):
        payload["reasoning_effort"] = t.get("reasoning_effort")
    return gate
