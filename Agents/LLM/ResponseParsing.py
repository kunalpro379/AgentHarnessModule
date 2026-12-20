from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from Agents.Types.Messages import ModelResponse, ToolCall, Usage

_CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)


def _decode_call(blob: str) -> tuple[ToolCall | None, str | None]:
    try:
        obj: Any = json.loads(blob)
    except json.JSONDecodeError as e:
        snippet = blob[max(0, e.pos - 30): e.pos + 30].replace("\n", "\\n")
        return None, f"invalid JSON in tool call ({e.msg} at char {e.pos}): ...{snippet}..."
    if not isinstance(obj, dict):
        return None, f"tool call must be a JSON object, got {type(obj).__name__}"
    name = obj.get("name")
    if not isinstance(name, str) or not name:
        return None, 'tool call needs a string "name" field'
    args = obj.get("arguments", obj.get("parameters", {}))
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except json.JSONDecodeError as e:
            return None, f"arguments for {name!r} are a string that is not valid JSON ({e.msg})"
    if not isinstance(args, dict):
        return None, f"arguments for {name!r} must be a JSON object"
    return ToolCall(name=name, arguments=args, raw=blob), None


def response_from_text(text: str, usage: Usage | None = None,
                       call_ids: list[str] | None = None) -> ModelResponse:
    resp = ModelResponse(text="", usage=usage or Usage(), raw=text)
    matches = list(_CALL_RE.finditer(text))
    if not matches:
        stripped = text.strip()
        if stripped.startswith("{") and '"name"' in stripped:
            blob = stripped
            call, err = _decode_call(blob)
            if call is not None:
                call.id = call_ids[0] if call_ids else "call_0000"
                resp.tool_calls.append(call)
            else:
                resp.parse_errors.append(err or "unparseable tool call")
            resp.text = text[:text.find(blob)] + text[text.find(blob) + len(blob):]
            resp.text = resp.text.strip()
            return resp
        resp.text = text
        return resp
    parts: list[str] = []
    cursor = 0
    for i, m in enumerate(matches):
        parts.append(text[cursor:m.start()])
        blob = m.group(1)
        call, err = _decode_call(blob)
        if call is not None:
            call.id = call_ids[i] if call_ids and i < len(call_ids) else f"call_{i:04d}"
            resp.tool_calls.append(call)
        else:
            resp.parse_errors.append(err or "unparseable tool call")
        cursor = m.end()
    parts.append(text[cursor:])
    resp.text = "".join(parts).strip()
    return resp


def parse_openai_tool_calls(raw_calls: list[dict[str, Any]]) -> tuple[list[ToolCall], list[str]]:
    calls: list[ToolCall] = []
    errors: list[str] = []
    for i, rc in enumerate(raw_calls or []):
        fn = rc.get("function") or {}
        name = fn.get("name") or rc.get("name") or ""
        args_raw = fn.get("arguments", rc.get("arguments", {}))
        try:
            args = json.loads(args_raw) if isinstance(args_raw, str) else (args_raw or {})
        except json.JSONDecodeError as e:
            errors.append(f"invalid JSON arguments for {name!r} ({e.msg})")
            continue
        if not isinstance(args, dict):
            errors.append(f"arguments for {name!r} must be a JSON object")
            continue
        if not name:
            errors.append("tool call needs a function name")
            continue
        calls.append(ToolCall(name=name, arguments=args,
                              id=str(rc.get("id") or f"call_{i:04d}")))
    return calls, errors
