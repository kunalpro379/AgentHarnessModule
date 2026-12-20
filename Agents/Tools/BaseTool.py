from __future__ import annotations

import enum
import inspect
import types
import typing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Union, get_args, get_origin

from Agents.HITL.Permission import Risk

_PRIMITIVES = {
    str: {"type": "string"},
    int: {"type": "integer"},
    float: {"type": "number"},
    bool: {"type": "boolean"},
    dict: {"type": "object"},
    list: {"type": "array"},
}


class ToolError(Exception):
    pass


@dataclass
class ToolOutput:
    content: str
    is_error: bool = False
    kind: str = "text"
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolContext:
    workspace: Path
    sandbox: Any = None
    files: Any = None
    state: Any = None
    cancel_signal: Any = None
    jail: Any = None


@dataclass
class Tool:
    name: str
    fn: Callable[..., Any]
    description: str
    parameters: dict[str, Any]
    risk: Risk | Callable[[dict], Risk] = Risk.READ
    context_param: str | None = None

    def risk_for(self, arguments: dict) -> Risk:
        if callable(self.risk):
            return self.risk(arguments)
        return self.risk

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def parse_docstring(doc: str | None) -> tuple[str, dict[str, str]]:
    if not doc:
        return "", {}
    lines = doc.strip().splitlines()
    summary_lines: list[str] = []
    param_docs: dict[str, str] = {}
    in_args = False
    current_param: str | None = None
    current_lines: list[str] = []
    for line in lines[1:] if lines and not lines[0].strip() else lines:
        stripped = line.strip()
        if stripped.lower() in ("args:", "arguments:"):
            in_args = True
            continue
        if in_args:
            if stripped.startswith(("Returns:", "Raises:", "Note:")) or (stripped and not stripped.startswith((" ", "\t")) and ":" not in stripped and current_param is None):
                in_args = False
            elif stripped and not line.startswith((" ", "\t")):
                in_args = False
        if in_args and ":" in stripped:
            name, _, rest = stripped.partition(":")
            name = name.strip()
            if name.isidentifier():
                if current_param is not None:
                    param_docs[current_param] = " ".join(current_lines).strip()
                current_param = name
                current_lines = [rest.strip()] if rest.strip() else []
                continue
        if current_param is not None:
            current_lines.append(stripped)
    if current_param is not None:
        param_docs[current_param] = " ".join(current_lines).strip()
    first = lines[0].strip() if lines else ""
    if first:
        summary_lines.append(first)
    for line in lines[1:]:
        s = line.strip()
        if not s:
            if summary_lines:
                break
            continue
        if s.lower().startswith("args:"):
            break
        summary_lines.append(s)
    return " ".join(summary_lines).strip(), param_docs


def type_to_schema(tp: Any) -> dict[str, Any]:
    if tp in _PRIMITIVES:
        return dict(_PRIMITIVES[tp])
    if inspect.isclass(tp) and issubclass(tp, enum.Enum):
        return {"type": "string", "enum": [m.value for m in tp]}
    origin, args = get_origin(tp), get_args(tp)
    if origin is Literal:
        kinds = {type(a) for a in args}
        base = type_to_schema(kinds.pop()) if len(kinds) == 1 else {}
        return {**base, "enum": list(args)}
    if origin in (Union, types.UnionType):
        non_null = [a for a in args if a is not type(None)]
        if len(non_null) == 1:
            return type_to_schema(non_null[0])
        return {"anyOf": [type_to_schema(a) for a in non_null]}
    if origin in (list, tuple, set, frozenset) or tp in (list, tuple, set, frozenset):
        return {"type": "array", "items": type_to_schema(args[0])} if args else {"type": "array"}
    if origin is dict or tp is dict or tp == dict:
        return {"type": "object"}
    if tp is Any or tp is inspect.Parameter.empty:
        return {}
    raise TypeError(f"no JSON schema for type hint {tp!r}")


def _coerce(value: Any, schema: dict[str, Any]) -> Any:
    if isinstance(value, str) and schema.get("type") == "integer":
        try:
            return int(value)
        except ValueError:
            pass
    if isinstance(value, str) and schema.get("type") == "number":
        try:
            return float(value)
        except ValueError:
            pass
    if isinstance(value, str) and schema.get("type") == "boolean" and value.lower() in ("true", "false"):
        return value.lower() == "true"
    return value


def check_value(value: Any, schema: dict[str, Any], key: str) -> list[str]:
    expected = schema.get("type")
    if expected is None:
        return []
    ok = True
    if expected == "string":
        ok = isinstance(value, str)
    elif expected == "integer":
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif expected == "number":
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif expected == "boolean":
        ok = isinstance(value, bool)
    elif expected == "array":
        ok = isinstance(value, list)
    elif expected == "object":
        ok = isinstance(value, dict)
    if not ok:
        return [f"{key}: expected {expected}, got {type(value).__name__} {value!r}"]
    enum_vals = schema.get("enum")
    if enum_vals is not None and value not in enum_vals:
        return [f"{key}: expected one of {enum_vals}, got {value!r}"]
    return []


def build_tool(fn: Callable[..., Any], name: str | None = None,
               risk: Risk | Callable[[dict], Risk] = Risk.READ) -> Tool:
    hints = typing.get_type_hints(fn)
    summary, param_docs = parse_docstring(fn.__doc__)
    props: dict[str, Any] = {}
    required: list[str] = []
    context_param = None
    for pname, p in inspect.signature(fn).parameters.items():
        hint = hints.get(pname, Any)
        if hint is ToolContext:
            context_param = pname
            continue
        prop = type_to_schema(hint)
        if pname in param_docs:
            prop["description"] = param_docs[pname]
        if p.default is inspect.Parameter.empty:
            required.append(pname)
        elif p.default is not None:
            prop["default"] = p.default.value if isinstance(p.default, enum.Enum) else p.default
        props[pname] = prop
    params = {"type": "object", "properties": props, "required": required,
              "additionalProperties": False}
    return Tool(name or fn.__name__, fn, summary, params, risk, context_param)
