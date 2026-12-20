from __future__ import annotations

from typing import Any

from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput
from .ProjectMemory import ProjectMemory
from .RunMemory import RunMemory


def _memory(ctx: ToolContext) -> ProjectMemory:
    mem = getattr(ctx.state, "memory", None) if ctx.state else None
    if mem is None:
        raise ToolError("no memory attached to this agent")
    return mem


def remember(ctx: ToolContext, key: str, value: str,
             tags: list[str] | None = None) -> ToolOutput:
    """Save a fact to long-term project memory.

    Args:
        key: Short identifier for the fact, e.g. 'build-command'.
        value: The fact to remember.
        tags: Optional labels for later recall.
    """
    _memory(ctx).remember(key, value, tags)
    return ToolOutput(f"remembered {key!r}")


def recall(ctx: ToolContext, query: str = "", limit: int = 20) -> ToolOutput:
    """Search long-term project memory.

    Args:
        query: Text to match against keys, values and tags. Empty returns recent items.
        limit: Maximum items to return.
    """
    items = _memory(ctx).recall(query, limit)
    if not items:
        return ToolOutput("(memory is empty)")
    return ToolOutput("\n".join(f"- {i['key']}: {i['value']}" for i in items))


def forget(ctx: ToolContext, key: str) -> ToolOutput:
    """Delete a fact from long-term project memory.

    Args:
        key: The key passed to remember.
    """
    if _memory(ctx).forget(key):
        return ToolOutput(f"forgot {key!r}")
    return ToolOutput(f"no memory item with key {key!r}", is_error=True)


def past_runs(ctx: ToolContext, query: str = "", limit: int = 5) -> ToolOutput:
    """Recall summaries of previous agent runs on similar tasks.

    Args:
        query: Task text to match against past runs.
        limit: Maximum runs to return.
    """
    runs = getattr(ctx.state, "run_memory", None) if ctx.state else None
    if runs is None:
        raise ToolError("no run memory attached to this agent")
    items = runs.recall_similar(query or (ctx.state.task if ctx.state else ""), limit)
    if not items:
        return ToolOutput("(no similar past runs)")
    lines = []
    for r in items:
        lines.append(f"- [{r.get('status')}] {r.get('task', '')[:120]} "
                     f"steps={r.get('steps')} files={', '.join(r.get('files', [])[:6])}")
    return ToolOutput("\n".join(lines))


def _stores(ctx: ToolContext):
    mgr = getattr(ctx.state, "memory_stores", None) if ctx.state else None
    if mgr is None:
        raise ToolError("no memory stores configured for this agent")
    return mgr


def store_memory(ctx: ToolContext, store: str, content: str,
                 tags: list[str] | None = None) -> ToolOutput:
    """Save a note to a named long-term memory store.

    Args:
        store: Store name configured in memory/stores.json.
        content: The note or fact to store.
        tags: Optional labels for later search.
    """
    mgr = _stores(ctx)
    try:
        entry = mgr.add(store, str(content or ""),
                        metadata={"tags": list(tags or [])})
    except KeyError as e:
        raise ToolError(str(e)) from None
    return ToolOutput(f"stored in {store!r} (id={entry.metadata.get('id', '?')})")


def search_memory(ctx: ToolContext, query: str = "",
                  stores: list[str] | None = None,
                  limit: int = 10) -> ToolOutput:
    """Search across configured long-term memory stores.

    Args:
        query: Text to match. Empty returns recent entries.
        stores: Optional list of store names to limit the search.
        limit: Maximum entries to return.
    """
    mgr = _stores(ctx)
    entries = mgr.search(query or "", stores=stores,
                         options={"max_search_results": int(limit or 10)})
    if not entries:
        return ToolOutput("(no matching memories)")
    lines = []
    for e in entries:
        meta = e.metadata or {}
        tag = f" [{','.join(meta.get('tags', []))}]" if meta.get("tags") else ""
        lines.append(f"- [{e.store_name}]{tag} {e.content[:200]}")
    return ToolOutput("\n".join(lines))


def drop_memory(ctx: ToolContext, store: str, entry_id: str) -> ToolOutput:
    """Delete an entry from a named memory store.

    Args:
        store: Store name configured in memory/stores.json.
        entry_id: Entry id returned by store_memory or search_memory.
    """
    if _stores(ctx).remove(store, str(entry_id or "")):
        return ToolOutput(f"removed {entry_id} from {store!r}")
    return ToolOutput(f"no entry {entry_id!r} in {store!r}", is_error=True)


def register_memory_tools(registry) -> None:
    from Agents.HITL.Permission import Risk
    registry.register(remember, risk=Risk.WORKSPACE_WRITE)
    registry.register(recall, risk=Risk.READ)
    registry.register(forget, risk=Risk.WORKSPACE_WRITE)
    registry.register(past_runs, risk=Risk.READ)
    registry.register(store_memory, name="store_memory", risk=Risk.WORKSPACE_WRITE)
    registry.register(search_memory, name="search_memory", risk=Risk.READ)
    registry.register(drop_memory, name="drop_memory", risk=Risk.WORKSPACE_WRITE)
