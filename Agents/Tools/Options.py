from __future__ import annotations

from typing import Any

_BUILTIN_TOOLS = {
    "read_file", "list_dir", "write_file", "edit_file", "apply_patch",
    "search", "find_files", "find_symbol", "repo_map",
    "http_request", "web_search", "fetch_url",
    "run_command", "run_python", "run_tests", "run_linter",
    "run_typecheck", "build",
    "notebook", "sleep", "stop", "mcp",
    "update_plan", "HyperflowProgrammer",
    "git_status", "git_diff", "git_log", "checkpoint", "revert_to_checkpoint",
}

_PRESET_ALIASES = {
    "full": "full", "minimal": "minimal", "small-model": "small-model",
    "small_model": "small-model", "readonly": "minimal",
}


def normalize_tools_config(spec: Any) -> tuple[str, dict[str, Any]]:
    """Normalize a tools option into (preset, per-tool config).

    Accepts:
      "full" | "minimal" | "small-model"  -> preset passthrough
      {"shell": True, "edit_file": False, "run_command": {"description": "..."}}
          -> preset "full" filtered by the dict (False/None disables)
    """
    if spec is None:
        return "full", {}
    if isinstance(spec, str):
        key = _PRESET_ALIASES.get(spec.strip().lower(), spec.strip().lower())
        if key not in ("full", "minimal", "small-model"):
            raise ValueError(f"unknown tools preset {spec!r}")
        return key, {}
    if isinstance(spec, dict):
        cfg: dict[str, Any] = {}
        for name, value in spec.items():
            if value is False or value is None:
                cfg[str(name)] = False
            elif isinstance(value, dict):
                cfg[str(name)] = dict(value)
            else:
                cfg[str(name)] = True
        return "full", cfg
    raise ValueError(f"invalid tools spec {spec!r}")


def apply_tools_config(registry, preset: str,
                       config: dict[str, Any]) -> Any:
    """Filter an already-built registry by a normalized tools config.

    ``False``/``None`` values disable a tool; dict/True values leave it
    enabled (per-tool settings are applied by the tool factories where
    supported).
    """
    if not config:
        return registry
    for name, value in config.items():
        if value is False:
            registry.discard(str(name))
    return registry
