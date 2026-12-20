from __future__ import annotations

from .ChartTools import register_chart_tools
from .CodeTools import register_code_tools
from .DocumentExtractTool import register_document_extract_tools
from .EditTools import register_edit_tools
from .FilesystemTools import register_filesystem_tools
from .GitTools import register_git_tools
from .HttpTools import register_http_tools
from .McpRouter import register_mcp_router_tools
from .NotebookTool import register_notebook_tools
from .HyperflowProgrammer import register_hyperflow_programmer
from .Registry import ToolRegistry
from .SafePythonEvalTool import register_safe_python_eval_tools
from .SearchTools import register_search_tools
from .ShellTool import register_shell_tools
from .UtilityTools import register_utility_tools
from .VerificationTools import register_verification_tools
from .WebTools import register_web_tools
from Agents.Planning.Plan import update_plan
from Agents.HITL.Permission import Risk

_PRESETS = {
    "full": [
        "read_file", "list_dir", "write_file", "edit_file", "apply_patch",
        "search", "find_files", "find_symbol", "repo_map",
        "http_request", "web_search", "fetch_url",
        "run_command", "run_python", "run_tests", "run_linter",
        "run_typecheck", "build",
        "notebook", "sleep", "stop", "mcp", "generate_chart",
        "safe_python_eval", "extract_document_fields",
        "update_plan",
        "git_status", "git_diff", "git_log", "checkpoint", "revert_to_checkpoint",
    ],
    "minimal": ["read_file", "list_dir", "edit_file", "run_command"],
    "small-model": ["read_file", "edit_file", "run_command", "run_tests", "update_plan"],
}

_ALL_REGISTRARS = [
    register_filesystem_tools,
    register_chart_tools,
    register_edit_tools,
    register_search_tools,
    register_http_tools,
    register_web_tools,
    register_shell_tools,
    register_code_tools,
    register_safe_python_eval_tools,
    register_document_extract_tools,
    register_utility_tools,
    register_notebook_tools,
    register_mcp_router_tools,
    register_verification_tools,
    register_git_tools,
]


def coding_tools(preset: str | dict = "full",
                 tool_config: dict | None = None) -> ToolRegistry:
    from .Options import apply_tools_config, normalize_tools_config
    preset_name, cfg = normalize_tools_config(preset)
    if tool_config:
        cfg = {**cfg, **tool_config}
    registry = ToolRegistry()
    for register in _ALL_REGISTRARS:
        register(registry)
    registry.register(update_plan, risk=Risk.WORKSPACE_WRITE)
    register_hyperflow_programmer(registry)
    if preset_name == "full":
        return apply_tools_config(registry, preset_name, cfg)
    keep = set(_PRESETS.get(preset_name, _PRESETS["small-model"]))
    keep.add("HyperflowProgrammer")
    registry._tools = {k: v for k, v in registry._tools.items() if k in keep}
    return apply_tools_config(registry, preset_name, cfg)


def all_tool_names() -> list[str]:
    return _PRESETS["full"]
