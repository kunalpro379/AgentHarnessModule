

"""Shared CLI, UI banner, markdown, model, resource, and config helpers."""
from .AdaptationCli import (
    build_square_benchmark,
    print_square_rows,
    run_adaptation,
    square_engine,
    start_auto_square,
)
from .Banner import BANNER, print_finance_startup_status, print_harness_ready, print_run_result, splash
from .CliArgs import build_parser, parse_cli_args
from .InteractiveCli import run_autonomous, run_repl
from .MarkdownRenderer import pad_ansi, render_markdown, visible_len
from .ModelFactory import build_cli_model, default_model_name, resolve_model
from .ResourceLoader import attach_mcp_tools, discover_plugins, get_mcp_registry, mcp_config_paths
from .RuntimeConfig import (
    a2a_endpoints_from_env,
    load_agent_roster,
    load_runtime_config,
    save_agent_roster,
    save_runtime_config,
)

__all__ = [
    "BANNER",
    "a2a_endpoints_from_env",
    "attach_mcp_tools",
    "build_cli_model",
    "build_parser",
    "build_square_benchmark",
    "default_model_name",
    "discover_plugins",
    "get_mcp_registry",
    "load_agent_roster",
    "load_runtime_config",
    "mcp_config_paths",
    "pad_ansi",
    "parse_cli_args",
    "print_finance_startup_status",
    "print_harness_ready",
    "print_run_result",
    "print_square_rows",
    "render_markdown",
    "resolve_model",
    "run_adaptation",
    "run_autonomous",
    "run_repl",
    "save_agent_roster",
    "save_runtime_config",
    "splash",
    "square_engine",
    "start_auto_square",
    "visible_len",
]
