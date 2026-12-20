"""MCP server/tool metadata registry.

Populated from mcp.json server configs — nothing here is hardcoded per
server. Consumers (HITL policy, console printer, harness display) resolve
tool names through :func:`meta_for_tool` instead of matching prefixes.
"""
from __future__ import annotations

from typing import Any

_META_FIELDS = (
    "label", "kind", "color", "group", "risk", "tool_prefix",
    "action_labels", "arg_aliases", "description_max_chars",
)

# slug -> meta dict
_META: dict[str, dict[str, Any]] = {}


def register(server_name: str, cfg: dict[str, Any] | None) -> None:
    """Register display/risk metadata for an MCP server config."""
    from Agents.MCP.Registry import _server_slug

    slug = _server_slug(server_name)
    meta = {k: cfg[k] for k in _META_FIELDS if cfg and k in cfg}
    meta.setdefault("label", slug.replace("_", " "))
    _META[slug] = meta


def unregister(server_name: str) -> None:
    from Agents.MCP.Registry import _server_slug
    _META.pop(_server_slug(server_name), None)


def slugs() -> list[str]:
    """Registered server slugs, longest first (unambiguous prefix match)."""
    return sorted(_META, key=len, reverse=True)


def meta_for_server(server_name: str) -> dict[str, Any]:
    from Agents.MCP.Registry import _server_slug
    return dict(_META.get(_server_slug(server_name), {}))


def meta_for_tool(name: str) -> dict[str, Any] | None:
    """Return metadata for a qualified tool name ``mcp_<slug>_<tool>``."""
    if not name.startswith("mcp_"):
        return None
    rest = name[4:]
    for slug in slugs():
        prefix = slug + "_"
        if rest.startswith(prefix):
            meta = dict(_META[slug])
            meta["server"] = slug
            meta["tool"] = rest[len(prefix):]
            return meta
    return None


def clear() -> None:
    _META.clear()
