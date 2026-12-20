from __future__ import annotations

import time
from typing import Any

from Agents.HITL.Permission import Risk
from Agents.Plugins.Plugin import Plugin
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput


def _goal(state) -> dict | None:
    return state.extra.get("goal")


def goal(ctx: ToolContext, op: str, text: str | None = None,
         status: str | None = None, notes: str | None = None) -> ToolOutput:
    """Set, update, or clear the current run goal for iterative refinement.

    Args:
        op: set, status, note, clear.
        text: Goal description for op=set.
        status: New status for op=status (active, achieved, blocked).
        notes: Progress note appended for op=note.
    """
    op = (op or "").strip().lower()
    cur = ctx.state.extra.get("goal")

    if op == "set":
        text = (text or "").strip()
        if not text:
            raise ToolError("text required for set")
        ctx.state.extra["goal"] = {
            "text": text, "status": "active", "set_at": time.time(),
            "notes": [], "iterations": 0,
        }
        return ToolOutput(f"goal set: {text}")

    if cur is None:
        raise ToolError("no active goal; use op=set first")

    if op == "status":
        if status not in ("active", "achieved", "blocked"):
            raise ToolError("status must be active, achieved, or blocked")
        cur["status"] = status
        return ToolOutput(f"goal status -> {status}")

    if op == "note":
        note = (notes or "").strip()
        if not note:
            raise ToolError("notes required for note")
        cur["notes"].append({"t": time.time(), "text": note})
        cur["iterations"] = cur.get("iterations", 0) + 1
        return ToolOutput("goal note recorded")

    if op == "clear":
        ctx.state.extra.pop("goal", None)
        return ToolOutput("goal cleared")

    raise ToolError(f"unknown op {op!r}; expected set, status, note, clear")


def _goal_section(state) -> str:
    g = _goal(state)
    if not g:
        return ""
    lines = [f"[Goal] {g['text']}  (status: {g['status']})"]
    if g.get("notes"):
        lines.append("Progress notes:")
        lines += [f"- {n['text']}" for n in g["notes"][-5:]]
    if g["status"] == "active":
        lines.append("Keep working until the goal is achieved, then call "
                     "goal(op='status', status='achieved') with a note.")
    return "\n".join(lines)


class GoalPlugin(Plugin):
    name = "goal"

    def init_agent(self, agent: Any) -> None:
        agent.tools.register(goal, name="goal", risk=Risk.WORKSPACE_WRITE)

    def context_sections(self) -> dict[str, Any]:
        return {"goal": _goal_section}
