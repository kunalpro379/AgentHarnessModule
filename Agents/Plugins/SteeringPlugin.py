from __future__ import annotations

from typing import Any

from Agents.Plugins.Plugin import Plugin


def _steering_section(state) -> str:
    hints: list[str] = []
    errors = int(state.extra.get("consecutive_tool_errors", 0) or 0)
    if errors >= 3:
        hints.append(
            f"[Steering] {errors} consecutive tool errors — stop retrying the "
            "same approach. Re-read the error output, verify paths/arguments, "
            "or ask the user via ask_human before continuing.")
    elif errors >= 1:
        hints.append(
            "[Steering] Last tool call errored — check the error message and "
            "adjust arguments before retrying.")

    sigs = state.extra.get("call_signatures") or {}
    if sigs:
        top = max(sigs.values())
        if top >= 3:
            hints.append(
                f"[Steering] Same tool call repeated {top} times — you already "
                "have the result; proceed with it or change strategy.")

    plan = getattr(state, "plan", None)
    if plan is not None and getattr(plan, "steps", None):
        pending = [s for s in plan.steps if getattr(s, "status", "") == "pending"]
        if pending and state.step and state.step % 8 == 0:
            hints.append(
                f"[Steering] {len(pending)} plan steps still pending — keep "
                "advancing the plan or update it if the approach changed.")

    return "\n".join(hints)


class SteeringPlugin(Plugin):
    name = "steering"

    def context_sections(self) -> dict[str, Any]:
        return {"steering": _steering_section}
