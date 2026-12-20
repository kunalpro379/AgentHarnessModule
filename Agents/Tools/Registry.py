from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from Agents.Types.Messages import ToolCall
from .BaseTool import Tool, ToolContext, ToolError, ToolOutput, build_tool, check_value, _coerce

if TYPE_CHECKING:
    pass


def format_call_errors(call: ToolCall | None, errors: list[str]) -> str:
    head = f"Your call to {call.name!r} could not be used:" if call else "Your tool call could not be parsed:"
    return head + "\n" + "\n".join(f"- {e}" for e in errors)


class ToolRegistry:
    def __init__(self, coerce: bool = True):
        self._tools: dict[str, Tool] = {}
        self.coerce = coerce

    def register(self, fn: Callable[..., Any], name: str | None = None,
                 risk: Any = None) -> Tool:
        from Agents.HITL.Permission import Risk
        t = build_tool(fn, name=name, risk=risk if risk is not None else Risk.READ)
        self._tools[t.name] = t
        return t

    def tool(self, name: str | None = None, risk: Any = None):
        def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.register(fn, name=name, risk=risk)
            return fn
        return deco

    def add(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def discard(self, *names: str) -> None:
        for name in names:
            self._tools.pop(name, None)

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __getitem__(self, name: str) -> Tool:
        return self._tools[name]

    def __len__(self) -> int:
        return len(self._tools)

    def schemas(self) -> list[dict[str, Any]]:
        return [t.schema() for t in self._tools.values()]

    def validate(self, call: ToolCall) -> list[str]:
        if call.name not in self._tools:
            return [f"unknown tool {call.name!r}; available tools: {', '.join(self.names)}"]
        if not isinstance(call.arguments, dict):
            return [f"arguments must be a JSON object, got {type(call.arguments).__name__}"]
        params = self._tools[call.name].parameters or {}
        props = params.get("properties") or {}
        errors = [f"missing required argument {r!r}"
                  for r in params.get("required") or [] if r not in call.arguments]
        for key, value in list(call.arguments.items()):
            if key not in props:
                errors.append(f"unexpected argument {key!r}; allowed: {', '.join(props) or 'none'}")
                continue
            if self.coerce:
                value = call.arguments[key] = _coerce(value, props[key])
            errors += check_value(value, props[key], key)
        return errors

    def execute(self, call: ToolCall, ctx: ToolContext | None = None) -> ToolOutput:
        t = self._tools[call.name]
        kwargs = dict(call.arguments)
        if t.context_param:
            kwargs[t.context_param] = ctx
        try:
            out = t.fn(**kwargs)
        except ToolError as e:
            return ToolOutput(f"Error: {e}", is_error=True)
        except Exception as e:
            return ToolOutput(f"Error: {type(e).__name__}: {e}", is_error=True)
        return out if isinstance(out, ToolOutput) else ToolOutput(str(out))
