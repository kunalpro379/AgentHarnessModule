from __future__ import annotations

import time
import uuid
from pathlib import Path

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput
from Agents.Tools.ShellTool import format_exec

_MAX_NOTEBOOK_BYTES = 1_048_576
_OPS = ("create", "list", "read", "write", "clear")


def _notebooks(ctx: ToolContext) -> dict:
    return ctx.state.extra.setdefault("notebooks", {})


def _check_size(content: str) -> None:
    if len(content.encode("utf-8")) > _MAX_NOTEBOOK_BYTES:
        raise ToolError("notebook content exceeds 1 MiB limit")


def _read_range(text: str, read_range: list[int] | None) -> str:
    if not read_range:
        return text
    lines = text.splitlines()
    start = max(1, int(read_range[0])) - 1
    end = int(read_range[1]) if len(read_range) > 1 else len(lines)
    return "\n".join(lines[start:end])


def notebook(ctx: ToolContext, op: str, name: str = "default",
             content: str | None = None, old_str: str | None = None,
             new_str: str | None = None, insert_line: int | None = None,
             read_range: list[int] | None = None) -> ToolOutput:
    """Manage persistent text notebooks stored in agent state for the session.

    Ops: create, list, read, write (append via new_str, replace via
    old_str+new_str, or insert at insert_line), clear.

    Args:
        op: One of create, list, read, write, clear.
        name: Notebook name (default notebook).
        content: Full content for op=create.
        old_str: Exact text to replace for op=write.
        new_str: Replacement/appended text for op=write.
        insert_line: 1-based line number for line insertion on op=write.
        read_range: Optional [start, end] 1-based line range for op=read.
    """
    books = _notebooks(ctx)
    op = (op or "").strip().lower()
    name = (name or "default").strip() or "default"
    if op not in _OPS:
        raise ToolError(f"unknown op {op!r}; expected one of {_OPS}")

    if op == "list":
        if not books:
            return ToolOutput("(no notebooks)")
        return ToolOutput("\n".join(
            f"- {n}: {len(b.splitlines())} lines, {len(b.encode('utf-8'))} bytes"
            for n, b in sorted(books.items())))

    if op == "create":
        if name in books:
            raise ToolError(f"notebook {name!r} already exists; use write or clear")
        text = content or ""
        _check_size(text)
        books[name] = text
        return ToolOutput(f"created notebook {name!r} ({len(text)} chars)")

    if name not in books:
        raise ToolError(f"notebook {name!r} not found; ops: create, list")

    if op == "read":
        return ToolOutput(_read_range(books[name], read_range) or "(empty)")

    if op == "clear":
        books[name] = ""
        return ToolOutput(f"cleared notebook {name!r}")

    cur = books[name]
    modes = sum(1 for x in (old_str is not None, new_str is not None,
                            insert_line is not None) if x is not None)
    if modes != 1 and not (old_str is not None and new_str is not None):
        if modes == 0:
            raise ToolError("write needs new_str (append), old_str+new_str "
                            "(replace), or insert_line+new_str (insert)")
    if old_str is not None and new_str is not None:
        if cur.count(old_str) != 1:
            raise ToolError("old_str must match exactly once in the notebook")
        new = cur.replace(old_str, new_str, 1)
    elif insert_line is not None:
        if new_str is None:
            raise ToolError("insert_line requires new_str")
        lines = cur.splitlines()
        idx = max(0, min(int(insert_line) - 1, len(lines)))
        lines.insert(idx, new_str)
        new = "\n".join(lines)
    else:
        new = cur + ("\n" if cur and not cur.endswith("\n") else "") + (new_str or "")
    _check_size(new)
    books[name] = new
    return ToolOutput(f"updated notebook {name!r} ({len(new)} chars)")


def register_notebook_tools(registry) -> None:
    registry.register(notebook, name="notebook", risk=Risk.WORKSPACE_WRITE)
