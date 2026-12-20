from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput
from Agents.Types.Messages import ToolCall

_LIMITS = {"max_feed_duration_secs": 60.0, "max_turn_duration_secs": 60.0,
           "max_memory": 256 * 1024 * 1024, "max_suspensions": 1000}
_MAX_OUTPUT_CHARS = 200_000
_DEFAULT_TIMEOUT = 900.0
_SELF_NAMES = {"HyperflowProgrammer", "hfp"}

DESCRIPTION = (
    "Execute Python code that orchestrates the agent's other tools, each exposed "
    "as an async function taking keyword arguments -- always `await` them, e.g. "
    "`result = await read_file(path=\"/etc/hosts\")`. Only text sent to "
    "`print()` is returned; a tool's return value stays in local scope unless "
    "printed. A tool whose name is not a valid Python identifier is also "
    "available with non-word characters replaced by underscores. The code runs "
    "in a sandboxed Python subset: no filesystem, network, or subprocess "
    "access -- use the agent's tools for those. Use this to chain, loop over, "
    "filter, or parallelize tool calls in a single turn."
)


def _cap(raw: str, limit: int = _MAX_OUTPUT_CHARS) -> str:
    if len(raw) <= limit:
        return raw.strip()
    return f"{raw[:limit].strip()}\n[output truncated at {limit} characters]"


class _Output:
    def __init__(self) -> None:
        self.chunks: list[str] = []
        self.size = 0

    def __call__(self, stream: str, text: str) -> None:
        room = _MAX_OUTPUT_CHARS + 1 - self.size
        if room > 0:
            self.chunks.append(text[:room])
            self.size += len(text[:room])

    def text(self) -> str:
        return _cap("".join(self.chunks))


def _unwrap(out: ToolOutput) -> Any:
    content = getattr(out, "content", str(out))
    if getattr(out, "is_error", False):
        raise RuntimeError(str(content))
    try:
        return json.loads(content)
    except (TypeError, ValueError):
        return content


def _call_tool_sync(registry, ctx: ToolContext, name: str,
                    kwargs: dict[str, Any]) -> Any:
    call = ToolCall(name=name, arguments=dict(kwargs))
    return _unwrap(registry.execute(call, ctx))


def _available_tools(registry, allowed: list[str] | None) -> set[str]:
    try:
        names = set(registry.names)
    except Exception:
        names = set(getattr(registry, "_tools", {}))
    names -= _SELF_NAMES
    if allowed is None:
        return names
    return names & set(allowed)


def _build_lookup(registry, ctx: ToolContext, available: set[str]
                  ) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in sorted(available):
        def _make(n=name):
            async def fn(**kwargs):
                return await asyncio.to_thread(
                    _call_tool_sync, registry, ctx, n, kwargs)
            return fn
        out[name] = _make()
    aliases: dict[str, str] = {}
    for name in sorted(available):
        if name.isidentifier():
            continue
        alias = re.sub(r"\W", "_", name)
        if alias.isidentifier() and alias not in available \
                and alias not in aliases:
            aliases[alias] = name
    for alias, name in aliases.items():
        out[alias] = out[name]
    return out


async def _run(code: str, lookup: dict[str, Any], output: _Output,
               timeout: float | None) -> None:
    from pydantic_monty import AsyncMonty
    async def _go():
        async with AsyncMonty() as pool:
            async with pool.checkout(
                    script_name="<HyperflowProgrammer>",
                    limits=_LIMITS) as session:
                await session.feed_run(code, external_lookup=lookup,
                                        print_callback=output)
    if timeout:
        await asyncio.wait_for(_go(), timeout=timeout)
    else:
        await _go()


def register_hyperflow_programmer(registry, *,
                                 allowed_tools: list[str] | None = None,
                                 timeout: float | None = _DEFAULT_TIMEOUT,
                                 risk: Risk = Risk.DANGEROUS) -> None:
    def HyperflowProgrammer(ctx: ToolContext, code: str) -> ToolOutput:
        """Execute Python code with the agent's other tools as async functions.

        Args:
            code: Python code to execute. Use `await tool_name(...)` to call tools.
        """
        src = str(code or "").strip()
        if not src:
            raise ToolError("code must not be empty")
        available = _available_tools(registry, allowed_tools)
        lookup = _build_lookup(registry, ctx, available)
        output = _Output()
        try:
            asyncio.run(_run(src, lookup, output, timeout))
        except Exception as e:
            msg = getattr(e, "message", None) or str(e)
            return ToolOutput(f"{output.text()}\n\nError: {msg}".strip(),
                              is_error=True)
        return ToolOutput(output.text() or "(no output)")

    registry.register(HyperflowProgrammer,
                      name="HyperflowProgrammer", risk=risk)
