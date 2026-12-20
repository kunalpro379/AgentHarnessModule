from __future__ import annotations

import time
import uuid
from typing import Any

from Agents.HITL.Permission import Risk
from Agents.Plugins.Plugin import Plugin
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput

_STATUSES = ("pending", "in_progress", "done", "skipped")


def _todos(state) -> list[dict[str, Any]]:
    return state.extra.setdefault("todos", [])


def todo(ctx: ToolContext, op: str, content: str | None = None,
         todo_id: str | None = None, status: str | None = None) -> ToolOutput:
    """Maintain a structured task list across a multi-step run.

    Args:
        op: add, list, update, clear.
        content: Task text for op=add.
        todo_id: Todo id for op=update.
        status: New status for op=update (pending, in_progress, done, skipped).
    """
    items = _todos(ctx.state)
    op = (op or "").strip().lower()
    if op == "list":
        if not items:
            return ToolOutput("(no todos)")
        return ToolOutput("\n".join(
            f"[{i['status']}] {i['id']}: {i['content']}" for i in items))
    if op == "clear":
        items.clear()
        return ToolOutput("todos cleared")
    if op == "add":
        text = (content or "").strip()
        if not text:
            raise ToolError("content required for add")
        item = {"id": uuid.uuid4().hex[:8], "content": text,
                "status": "pending", "created": time.time()}
        items.append(item)
        return ToolOutput(f"added todo {item['id']}: {text}")
    if op == "update":
        target = next((i for i in items if i["id"] == todo_id), None)
        if target is None:
            raise ToolError(f"todo {todo_id!r} not found")
        if status is not None:
            if status not in _STATUSES:
                raise ToolError(f"status must be one of {_STATUSES}")
            target["status"] = status
        if content is not None:
            target["content"] = content
        return ToolOutput(f"updated todo {target['id']}: [{target['status']}] {target['content']}")
    raise ToolError(f"unknown op {op!r}; expected add, list, update, clear")


def _todos_section(state) -> str:
    items = state.extra.get("todos") or []
    active = [i for i in items if i.get("status") != "done"]
    if not active:
        return ""
    lines = ["[Todos] Track multi-step work with the todo tool:"]
    for i in items:
        mark = {"pending": "[ ]", "in_progress": "[>]", "done": "[x]",
                "skipped": "[-]"}.get(i.get("status"), "[ ]")
        lines.append(f"{mark} {i['content']}")
    return "\n".join(lines)


class TodosPlugin(Plugin):
    name = "todos"

    def init_agent(self, agent: Any) -> None:
        agent.tools.register(todo, name="todo", risk=Risk.WORKSPACE_WRITE)

    def context_sections(self) -> dict[str, Any]:
        return {"todos": _todos_section}
