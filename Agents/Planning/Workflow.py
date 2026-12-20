from __future__ import annotations

from typing import Any


def workflow_nudge(
    state: Any,
    step: int,
    max_steps: int | None,
    consecutive_errors: int = 0,
) -> str | None:
    plan = getattr(state, "plan", None)
    steps = getattr(plan, "steps", None) or []

    if consecutive_errors >= 2:
        return (
            "The last actions keep failing. Stop retrying the same approach: "
            "call update_plan to revise the remaining steps, try a different tool or strategy, "
            "or delegate for a fresh perspective."
        )

    if consecutive_errors == 1 and steps:
        return (
            "A tool error occurred. Update your plan with update_plan if the approach "
            "needs to adapt (mark blockers [!] or split/replace steps), then proceed."
        )

    if not steps:
        if step >= 2:
            return (
                "No plan yet. Call update_plan now with concrete steps "
                "(research -> act -> verify), then work through them dynamically."
            )
        return None

    pending = [s for s in steps if s.status == "pending"]
    current = getattr(plan, "current", None)

    if current is None and pending:
        return (
            "Your plan has pending steps but nothing in progress. "
            "Mark exactly one step [>] with update_plan and continue."
        )

    has_room = max_steps is None or max_steps <= 0 or step < max_steps
    last_updated = int(getattr(plan, "last_updated_step", 0) or 0)
    if current is not None and (step - last_updated) >= 3 and has_room:
        return (
            "Refresh your dynamic plan with update_plan: mark finished steps [x], "
            "add or split any newly discovered steps, and move [>] to your current focus."
        )

    if not pending and current is None and has_room:
        return (
            "Every plan step is done but the task is not finished. "
            "Verify the result (run_tests/run_linter) or call update_plan with "
            "the remaining work before declaring done."
        )

    return None
