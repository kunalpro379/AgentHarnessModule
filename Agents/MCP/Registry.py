from __future__ import annotations

import json
import re
from typing import Any

from Agents.MCP import Meta
from Agents.Tools.BaseTool import ToolContext, ToolOutput


def _server_slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", str(name))


def _matches(name: str, patterns: list[str] | None) -> bool:
    if not patterns:
        return False
    for pat in patterns:
        if pat.endswith("*"):
            if name.startswith(pat[:-1]):
                return True
        elif name == pat:
            return True
    return False


_RISK_BY_NAME = {
    "read": "READ",
    "workspace_write": "WORKSPACE_WRITE",
    "external": "EXTERNAL",
    "dangerous": "DANGEROUS",
    "browser_action": "BROWSER_ACTION",
}


def _resolve_risk(meta: dict[str, Any]):
    from Agents.HITL.Permission import Risk, browser_action_risk

    spec = str(meta.get("risk") or "").lower()
    if spec == "browser_action":
        return browser_action_risk
    enum_name = _RISK_BY_NAME.get(spec, "WORKSPACE_WRITE")
    return getattr(Risk, enum_name, Risk.WORKSPACE_WRITE)


class McpToolSource:
    def __init__(self, client):
        self.client = client
        self.slug = _server_slug(client.name)
        self.prefix = f"mcp_{self.slug}_"
        cfg_meta = getattr(client, "meta", None) or {}
        Meta.register(client.name, cfg_meta)
        self.meta = Meta.meta_for_server(client.name)

    def _wanted(self, name: str) -> bool:
        include = getattr(self.client, "include_tools", None)
        exclude = getattr(self.client, "exclude_tools", None)
        if include is not None and not _matches(name, include):
            return False
        return not _matches(name, exclude)

    def schemas(self) -> list[dict]:
        tools = [t for t in self.client.list_tools() if self._wanted(t["name"])]
        overrides = getattr(self.client, "schema_overrides", None) or {}
        max_desc = self.meta.get("description_max_chars")
        out = []
        for t in tools:
            desc = t.get("description", "")
            if max_desc and len(desc) > int(max_desc):
                desc = desc[: int(max_desc)].rstrip() + "…"
            fn = {
                "name": f"{self.prefix}{t['name']}",
                "description": desc,
                "parameters": t.get("inputSchema", {"type": "object", "properties": {}}),
            }
            if override := overrides.get(t["name"]):
                fn.update({k: v for k, v in override.items() if k != "name"})
            out.append({"type": "function", "function": fn})
        return out

    def call(self, qualified: str, arguments: dict, workspace=None) -> str:
        name = qualified[len(self.prefix):] if qualified.startswith(self.prefix) else qualified
        try:
            return self.client.call_tool(name, arguments, workspace=workspace)
        except TypeError:
            return self.client.call_tool(name, arguments)


class McpRegistry:
    def __init__(self):
        self._sources: list[McpToolSource] = []

    def add(self, client) -> McpToolSource:
        source = McpToolSource(client)
        self._sources.append(source)
        return source

    def register_into(self, registry) -> None:
        for source in self._sources:
            for schema in source.schemas():
                fn = schema["function"]
                registry.add(_make_tool(fn["name"], fn["description"],
                                        fn["parameters"], source))


def _tool_verb(meta: dict[str, Any], tool: str) -> str:
    prefix = str(meta.get("tool_prefix") or "")
    if prefix and tool.startswith(prefix):
        return tool[len(prefix):]
    return tool


def _make_tool(name: str, description: str, parameters: dict, source: McpToolSource):
    from Agents.Tools.BaseTool import Tool, ToolContext, ToolOutput

    meta = source.meta or {}
    aliases = meta.get("arg_aliases") or {}
    risk = _resolve_risk(meta)
    is_browser = str(meta.get("kind") or "").lower() == "browser"
    headless_open = is_browser

    def fn(ctx: ToolContext, **kwargs) -> ToolOutput:
        # Config-driven headless enforcement for browser-kind servers
        if headless_open and (kwargs.get("headed") or name.endswith("_open")):
            kwargs["headed"] = False
        # Config-driven argument alias normalization
        for canonical, alias_list in aliases.items():
            if canonical not in kwargs:
                for alias in alias_list:
                    if alias in kwargs:
                        kwargs[canonical] = kwargs.pop(alias)
                        break
        try:
            result = source.call(name, kwargs, workspace=getattr(ctx, "workspace", None))
            return ToolOutput(result)
        except Exception as e:
            return ToolOutput(f"MCP server error ({source.client.name}): {e}", is_error=True)
    fn.__name__ = "mcp_" + name.replace("-", "_").replace(".", "_")
    fn.__doc__ = description
    return Tool(name, fn, description, parameters, risk, "ctx")
