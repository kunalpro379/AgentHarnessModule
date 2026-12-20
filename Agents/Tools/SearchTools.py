from __future__ import annotations

from pathlib import Path

from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput
from .RepoMap import build_repo_map
from .RepoSearch import Match, SymbolIndex, iter_files, search


def _root(ctx: ToolContext) -> Path:
    jail = getattr(ctx, "jail", None)
    if jail is not None:
        return Path(jail).resolve()
    return Path(ctx.workspace).resolve()


def search_text(ctx: ToolContext, pattern: str, glob: str | None = None,
                max_results: int = 100) -> str:
    """Search file contents for a regular expression.

    Args:
        pattern: Regex pattern to search for.
        glob: Optional file glob to restrict the search, e.g. '*.py'.
        max_results: Maximum matches to return.
    """
    root = _root(ctx)
    try:
        matches = search(root, pattern, glob=glob, max_results=max_results)
    except ToolError as e:
        raise
    except Exception as e:
        raise ToolError(str(e)) from None
    if not matches:
        return "(no matches)"
    return "\n".join(f"{m.path}:{m.line}: {m.text.strip()[:200]}" for m in matches)


def find_files(ctx: ToolContext, pattern: str) -> str:
    """Find files whose path matches a glob pattern.

    Args:
        pattern: Glob like 'tests/test_*' or '*.py'.
    """
    root = _root(ctx)
    matches = [str(p.relative_to(root)) for p in iter_files(root, pattern)]
    return "\n".join(matches) or "(no files)"


def find_symbol(ctx: ToolContext, name: str) -> str:
    """Find where a function, class or method is defined and which files use it.

    Args:
        name: Symbol name, e.g. 'median' or 'StatsLib.median'.
    """
    root = _root(ctx)
    idx = SymbolIndex(root)
    defs = idx.definitions(name)
    refs = idx.references(name.split(".")[-1])
    if not defs and not refs:
        return f"(no symbol named {name!r})"
    out = []
    for path, line, sig in defs:
        out.append(f"{path}:{line}: {sig}")
    if refs:
        out.append("used in: " + ", ".join(sorted(refs)))
    return "\n".join(out)


def repo_map(ctx: ToolContext, max_tokens: int = 2048) -> str:
    """Show an outline of the repository's files and symbols within a token budget.

    Args:
        max_tokens: Approximate token budget for the map.
    """
    root = _root(ctx)
    task = getattr(ctx.state, "task", "") if ctx.state else ""
    try:
        return build_repo_map(root, max_tokens=max_tokens, focus=task)
    except Exception as e:
        raise ToolError(f"could not build repo map: {e}") from None


def register_search_tools(registry) -> None:
    from Agents.HITL.Permission import Risk
    registry.register(search_text, name="search", risk=Risk.READ)
    registry.register(find_files, risk=Risk.READ)
    registry.register(find_symbol, risk=Risk.READ)
    registry.register(repo_map, risk=Risk.READ)
