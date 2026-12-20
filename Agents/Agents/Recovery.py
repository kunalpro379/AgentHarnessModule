from __future__ import annotations

from typing import Any


def _is_tool_call_block(block: Any) -> bool:
    if isinstance(block, dict):
        return "tool_calls" in block or "toolCall" in block or "toolUse" in block
    return hasattr(block, "tool_calls") and bool(getattr(block, "tool_calls", None))


def recover_truncated_tool_calls(messages: list[dict]) -> list[dict]:
    """Replace dangling/incomplete tool calls with explanatory text.

    Used when a model response was truncated (e.g. max tokens) leaving
    tool_call entries without matching tool results.
    """
    out: list[dict] = []
    pending: dict[str, str] = {}
    for msg in messages:
        role = msg.get("role")
        if role == "assistant" and msg.get("tool_calls"):
            calls = msg.get("tool_calls") or []
            truncated = any(
                not (c.get("function", {}).get("arguments") or "").strip()
                or "..." in str(c.get("raw", ""))
                for c in calls if isinstance(c, dict))
            if truncated:
                names = [c.get("function", {}).get("name", "?")
                         for c in calls if isinstance(c, dict)]
                text = ("The tool call(s) " + ", ".join(names) +
                        " were incomplete due to output token limits.")
                out.append({"role": "assistant", "content": text})
                continue
            for c in calls:
                cid = c.get("id") or c.get("tool_call_id") or ""
                if cid:
                    pending[cid] = c.get("function", {}).get("name", "?")
            out.append(msg)
        elif role == "tool":
            cid = msg.get("tool_call_id") or msg.get("id") or ""
            pending.pop(cid, None)
            out.append(msg)
        else:
            out.append(msg)
    for cid, name in pending.items():
        out.append({"role": "tool", "tool_call_id": cid, "name": name,
                    "content": f"Tool {name} was not executed: the preceding "
                               "model response was truncated."})
    return out
