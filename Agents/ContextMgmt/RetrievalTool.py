from __future__ import annotations

import json
from typing import Any, Callable

from Agents.ContextMgmt.Stash import Stash

RETRIEVAL_TOOL_NAME = "retrieve_offloaded_context"

RETRIEVAL_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": RETRIEVAL_TOOL_NAME,
        "description": (
            "Retrieve original content that was offloaded from the context "
            "window. Pass a stash reference key (from a [ref: ...] marker) or "
            "a prefix to list matching keys."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "ref": {"type": "string",
                        "description": "Stash reference key or prefix"},
            },
            "required": ["ref"],
        },
    },
}


def _render(data: Any) -> str:
    if isinstance(data, str):
        return data
    return json.dumps(data, ensure_ascii=False, default=str)


def create_retrieval_tool(stash: Stash) -> tuple[dict[str, Any], Callable[[str, dict], str]]:
    """Return (tool_schema, executor) bound to a stash instance."""

    def execute(ref: str, args: dict[str, Any]) -> str:
        key = str(args.get("ref") or ref or "")
        if not key:
            return "error: ref required"
        data = stash.read(key)
        if data is not None:
            return _render(data)[:20000]
        matches = stash.keys(key)
        if matches:
            return "matching keys:\n" + "\n".join(matches[:50])
        return f"not found: {key}"

    return RETRIEVAL_TOOL_SCHEMA, execute
