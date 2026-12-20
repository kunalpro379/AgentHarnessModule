from __future__ import annotations

from pathlib import Path

from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput
from .Editing import Applied, EditError, apply_hunks, apply_search_replace, parse_unified_diff
from .FilesystemTools import resolve


def _load(ctx: ToolContext, path: str) -> tuple[Path, str]:
    full = resolve(ctx, path)
    if not full.is_file():
        raise ToolError(f"no such file: {path}")
    if ctx.files is not None:
        ctx.files.check_fresh(full)
    return full, full.read_text(encoding="utf-8", errors="replace")


def _save(ctx: ToolContext, full: Path, applied: Applied, rel: str) -> ToolOutput:
    full.write_text(applied.text, encoding="utf-8")
    if ctx.files is not None:
        ctx.files.mark_written(full, applied.text)
    return ToolOutput(f"edited {rel} ({applied.strategy}, {applied.edits} edit(s))",
                      kind="patch",
                      data={"path": str(full), "strategy": applied.strategy, "edits": applied.edits})


def edit_file(ctx: ToolContext, path: str, search: str, replace: str,
              replace_all: bool = False) -> ToolOutput:
    """Replace text in a file using search and replace.

    Args:
        path: File path relative to the workspace root. Must have been read first.
        search: Exact text to find, copied from the file.
        replace: Replacement text.
        replace_all: Replace every occurrence instead of requiring a unique match.
    """
    full, text = _load(ctx, path)
    try:
        applied = apply_search_replace(text, search, replace, replace_all=replace_all)
    except EditError as e:
        raise ToolError(str(e)) from None
    return _save(ctx, full, applied, path)


def apply_patch(ctx: ToolContext, patch: str) -> ToolOutput:
    """Apply a unified diff patch, possibly spanning several files.

    Args:
        patch: Unified diff text with --- a/path and +++ b/path headers and @@ hunks.
    """
    files = _split_patch_files(patch)
    if not files:
        raise ToolError("patch contains no file diffs")
    results: list[str] = []
    staged: list[tuple[Path, str, str]] = []
    root = Path(ctx.workspace).resolve()
    for rel, diff in files:
        full = resolve(ctx, rel)
        if not full.is_file():
            raise ToolError(f"no such file in patch: {rel}")
        if ctx.files is not None:
            ctx.files.check_fresh(full)
        old = full.read_text(encoding="utf-8", errors="replace")
        hunks = parse_unified_diff(diff)
        try:
            applied = apply_hunks(old, hunks, strict=False)
        except EditError as e:
            raise ToolError(f"{rel}: {e}") from None
        staged.append((full, applied.text, rel))
        results.append(f"{rel}: {applied.strategy}, {applied.edits} hunk(s)")
    for full, new_text, rel in staged:
        full.write_text(new_text, encoding="utf-8")
        if ctx.files is not None:
            ctx.files.mark_written(full, new_text)
    return ToolOutput("patch applied:\n" + "\n".join(results), kind="patch",
                      data={"files": [r[2] for r in staged]})


def _split_patch_files(patch: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    current_path: str | None = None
    current: list[str] = []
    for line in patch.splitlines():
        if line.startswith("--- "):
            if current_path is not None:
                out.append((current_path, "\n".join(current)))
            current_path = None
            current = []
            continue
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target.startswith("b/"):
                target = target[2:]
            current_path = target
            continue
        if current_path is not None:
            current.append(line)
    if current_path is not None:
        out.append((current_path, "\n".join(current)))
    return [(p, d) for p, d in out if d.strip()]


def register_edit_tools(registry) -> None:
    from Agents.HITL.Permission import Risk
    registry.register(edit_file, risk=Risk.WORKSPACE_WRITE)
    registry.register(apply_patch, risk=Risk.WORKSPACE_WRITE)
