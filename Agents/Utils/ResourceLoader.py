"""MCP server discovery/registration and plugin loading helpers."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Optional

from Agents.Utils.RuntimeConfig import harness_root, load_runtime_config

_MCP_LOCK = threading.Lock()
_MCP_CACHE: dict[str, Any] = {}
_PLUGIN_LOCK = threading.Lock()
_PLUGIN_CACHE: dict[str, Any] = {}


def mcp_config_paths(workspace: Path, mcp_config: Optional[str] = None) -> list[Path]:
    """Resolve candidate MCP JSON configs from CLI override and runtime.json."""
    from Agents.Paths import agents_dir

    ws = Path(workspace).resolve()
    cfg = load_runtime_config(ws)
    templates = cfg.get("mcp_config_paths") or []
    paths: list[Path] = []
    if mcp_config:
        paths.append(Path(mcp_config))
    ctx = {
        "agents_dir": str(agents_dir(ws)),
        "harness_dir": str(harness_root()),
        "workspace": str(ws),
    }
    for tmpl in templates:
        cand = Path(str(tmpl).format(**ctx))
        if cand.exists() and cand not in paths:
            paths.append(cand)
    return paths


def attach_mcp_tools(
    workspace: Path,
    tools,
    *,
    mcp_config: Optional[str] = None,
    no_mcp: bool = False,
    console=None,
) -> int:
    """Connect workspace MCP servers and register their tools into ToolRegistry (skipped if disabled)."""
    cfg = load_runtime_config(Path(workspace).resolve())
    if no_mcp or not bool(cfg.get("enable_mcp", False)):
        return 0
    from Agents.MCP import connect_servers_parallel, load_server_configs, register_into_tools

    configs: dict[str, Any] = {}
    for path in mcp_config_paths(workspace, mcp_config):
        if not path.exists():
            if console:
                console.warn(f"MCP config not found: {path}")
            continue
        try:
            loaded = load_server_configs(path)
            configs.update(loaded)
            if console:
                console.dim(f"  {path.name}: {len(loaded)} server(s)")
        except Exception as exc:
            if console:
                console.warn(f"  {path.name}: {exc}")
    if not configs:
        return 0

    connected: list[tuple[str, int]] = []
    errors: list[str] = []

    def on_connect(name: str, n_tools: int) -> None:
        connected.append((name, n_tools))

    if console:
        from Agents.Cli.Console import C_INDIA_GREEN, C_SLATE, Spinner

        console.dim("  connecting MCP servers (first run can be slow while uvx resolves)...")
        with Spinner("connecting MCP servers", frames="fill", min_time=0.3) as sp:
            registry, errors = connect_servers_parallel(configs, on_connect=on_connect)
            total = sum(register_into_tools(registry, tools).values())
            sp.done()
        items = [f"{name} ({n})" for name, n in connected] + [f"err: {err}" for err in errors]
        if items:
            console.line("  " + console.paint(C_INDIA_GREEN, "✓") + " " + console.paint(C_SLATE, "mcp: " + ", ".join(items)))
        return total

    try:
        registry, _ = connect_servers_parallel(configs)
        return sum(register_into_tools(registry, tools).values())
    except Exception:
        return 0


def get_mcp_registry(workspace: Path) -> Any:
    """Cached MCP connection helper used in Webserver mode."""
    from Agents.MCP import connect_servers_parallel, load_server_configs

    key = str(Path(workspace).resolve())
    with _MCP_LOCK:
        if key in _MCP_CACHE:
            return _MCP_CACHE[key]
        mcp_configs: dict[str, Any] = {}
        for candidate in mcp_config_paths(Path(workspace)):
            try:
                mcp_configs.update(load_server_configs(candidate))
            except Exception:
                pass
        registry = None
        if mcp_configs:
            try:
                registry, _ = connect_servers_parallel(mcp_configs)
            except Exception:
                registry = None
        _MCP_CACHE[key] = registry
        return registry


def discover_plugins(workspace: Path, *, use_cache: bool = False, console=None) -> Any:
    """Discover workspace plugins (disabled when runtime.json enable_plugins=false or finance profile)."""
    from Agents.Paths import plugins_dir
    from Agents.Plugins.Plugin import PluginRegistry

    resolved = Path(workspace).resolve()
    cfg = load_runtime_config(resolved)
    if not bool(cfg.get("enable_plugins", False)) or str(cfg.get("active_profile", "")) == "finance":
        return PluginRegistry()
    if use_cache:
        key = str(resolved)
        with _PLUGIN_LOCK:
            if key in _PLUGIN_CACHE:
                return _PLUGIN_CACHE[key]
            plugins = PluginRegistry()
            p_dir = plugins_dir(resolved)
            if p_dir.is_dir():
                try:
                    plugins.discover(p_dir)
                except Exception:
                    pass
            _PLUGIN_CACHE[key] = plugins
            return plugins

    plugins = PluginRegistry()
    p_dir = plugins_dir(resolved)
    if p_dir.is_dir():
        if console:
            from Agents.Cli.Console import Spinner

            with Spinner("loading plugins", frames="rain", min_time=0.3) as sp:
                count = plugins.discover(p_dir)
                sp.done(console.paint("bold_green", "✓") + f" {count} plugin(s)")
        else:
            plugins.discover(p_dir)
    return plugins
