from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def resolve(ctx: ToolContext, path: str) -> Path:
    root = Path(ctx.workspace).resolve()
    full = (root / path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
    jail = getattr(ctx, "jail", None)
    if jail is not None:
        jroot = Path(jail).resolve()
        if not full.is_relative_to(jroot):
            raise ToolError(
                f"path {path!r} is outside .agents — codebase access is "
                "disabled for this agent")
        return full
    if not full.is_relative_to(root):
        raise ToolError(f"path {path!r} is outside the workspace")
    return full


@dataclass
class FileTracker:
    seen: dict[str, str] = field(default_factory=dict)

    def mark_read(self, path: Path, text: str) -> None:
        self.seen[str(path)] = digest(text)

    def check_fresh(self, path: Path) -> None:
        if not path.exists():
            return
        key = str(path)
        if key not in self.seen:
            raise ToolError(f"read {path.name} before editing it")
        try:
            current = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            raise ToolError(f"cannot read {path}: {e}") from None
        if self.seen[key] != digest(current):
            raise ToolError(f"{path.name} changed since you last read it; read it again before editing")

    def mark_written(self, path: Path, text: str) -> None:
        self.seen[str(path)] = digest(text)


def number_lines(text: str, start: int) -> str:
    width = len(str(start + text.count("\n")))
    return "\n".join(f"{i + start:>{width}} | {line}" for i, line in enumerate(text.split("\n")))


def read_file(ctx: ToolContext, path: str, start: int = 1, end: int | None = None) -> str:
    """Read a text file and return it with line numbers.

    Args:
        path: File path relative to the workspace root.
        start: First line to show (1-based).
        end: Last line to show (inclusive). Omit to read up to 400 lines.
    """
    full = resolve(ctx, path)
    if not full.is_file():
        raise ToolError(f"no such file: {path}")
    text = full.read_text(encoding="utf-8", errors="replace")
    if ctx.files is not None:
        ctx.files.mark_read(full, text)
    lines = text.splitlines()
    end = min(end or start + 399, len(lines))
    body = number_lines("\n".join(lines[start - 1:end]), start)
    more = f"\n[lines {start}-{end} of {len(lines)}]" if end < len(lines) or start > 1 else ""
    return body + more


def list_dir(ctx: ToolContext, path: str = ".", depth: int = 2) -> str:
    """List files and directories under a workspace path.

    Args:
        path: Directory relative to the workspace root.
        depth: How many levels deep to list.
    """
    full = resolve(ctx, path)
    if not full.is_dir():
        raise ToolError(f"no such directory: {path}")
    skip = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build"}
    out: list[str] = []

    def walk(d: Path, level: int) -> None:
        if level > depth or len(out) > 400:
            return
        try:
            entries = sorted(d.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except OSError:
            return
        for e in entries:
            if e.name in skip or e.name.startswith(".") and e.name not in (".",):
                continue
            rel = e.relative_to(Path(ctx.workspace).resolve())
            out.append(str(rel) + ("/" if e.is_dir() else ""))
            if e.is_dir():
                walk(e, level + 1)

    walk(full, 1)
    return "\n".join(out) or "(empty)"


def write_file(ctx: ToolContext, path: str, content: str) -> ToolOutput:
    """Create or overwrite a text file in the workspace.

    Args:
        path: File path relative to the workspace root.
        content: Full file content.
    """
    full = resolve(ctx, path)
    if full.exists() and ctx.files is not None:
        ctx.files.check_fresh(full)
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content, encoding="utf-8")
    if ctx.files is not None:
        ctx.files.mark_written(full, content)
    return ToolOutput(f"wrote {len(content)} chars to {path}", kind="patch",
                      data={"path": str(full), "bytes": len(content)})


def register_filesystem_tools(registry) -> None:
    from Agents.HITL.Permission import Risk
    registry.register(read_file, risk=Risk.READ)
    registry.register(list_dir, risk=Risk.READ)
    registry.register(write_file, risk=Risk.WORKSPACE_WRITE)
