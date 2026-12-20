"""CLI argument parser backed by runtime.json defaults."""
from __future__ import annotations

import argparse
from typing import Sequence

from Agents.LLM import ModelRegistry
from Agents.Utils.RuntimeConfig import load_runtime_config


def build_parser() -> argparse.ArgumentParser:
    """Create the Hyperflow CLI argument parser from runtime.json defaults."""
    cfg = load_runtime_config()
    agent = cfg.get("agent") or {}
    adapt = cfg.get("adaptation") or {}
    server = cfg.get("server") or {}

    parser = argparse.ArgumentParser(
        prog="finance-harness",
        description="InvestmentZ Finance Harness — Partner Co-pilot CLI",
    )
    parser.add_argument("task", nargs="?", default="", help="Task for the agent")
    parser.add_argument("--workspace", "-w", default=".", help="Workspace directory")
    parser.add_argument(
        "--profile",
        default=str(cfg.get("active_profile", "finance")),
        choices=["finance", "default"],
        help="Active harness profile",
    )
    parser.add_argument("--partner", default="PRN0001", help="Referral partner ID or code (finance profile)")
    parser.add_argument(
        "--provider",
        "-p",
        default=str(cfg.get("default_provider", "nemotron")),
        choices=ModelRegistry.kinds(),
        help="Model provider",
    )
    parser.add_argument("--model", "-m", default=None, help="Model name")
    parser.add_argument("--api-key", default=None, help="API key (default: provider env var)")
    parser.add_argument("--sandbox", default=str(agent.get("sandbox", "local")), choices=["local", "docker"])
    parser.add_argument("--preset", default=str(agent.get("preset", "full")), choices=["full", "minimal", "small-model"])
    parser.add_argument(
        "--max-steps",
        type=int,
        default=agent.get("max_steps"),
        help="Optional step cap (default: unlimited)",
    )
    parser.add_argument(
        "--budget",
        type=int,
        default=int(agent.get("cli_context_budget", 24576)),
        help="Context token budget",
    )
    parser.add_argument("--log", default=None, help="JSONL event log path")
    parser.add_argument("--interactive", dest="interactive", action="store_true", default=True)
    parser.add_argument("--no-interactive", dest="interactive", action="store_false")
    parser.add_argument("--memory", dest="memory", action="store_true", default=bool(agent.get("memory", True)))
    parser.add_argument("--no-memory", dest="memory", action="store_false")
    parser.add_argument("--autonomous", action="store_true")
    parser.add_argument("--memory-path", default="")
    parser.add_argument("--mcp-config", default=None)
    parser.add_argument("--no-mcp", action="store_true", help="Disable MCP servers")
    parser.add_argument("--no-background", dest="background", action="store_false", default=True)
    parser.add_argument(
        "--auto-approve",
        default=str(agent.get("auto_approve", "workspace_write")),
        choices=["read", "workspace_write", "external"],
    )
    parser.add_argument("--image", default=str(agent.get("sandbox_image", "python:3.12-slim")), help="Docker image")
    parser.add_argument("--benchmark", choices=["jobbench", "workbuddy", "harveylab"], default=None)
    parser.add_argument("--dataset-root", default=str(adapt.get("dataset_root", ".agents/.harness/adaptation/datasets")))
    parser.add_argument("--square-output", default=str(adapt.get("output_root", ".agents/.harness/adaptation")))
    parser.add_argument("--square-k", type=int, default=int(adapt.get("k", 1)))
    parser.add_argument("--square-mode", choices=["parallel", "sequential"], default=str(adapt.get("mode", "parallel")))
    parser.add_argument("--square-seed", type=int, default=None)
    parser.add_argument("--square-tasks", type=int, default=None)
    parser.add_argument("--adapt-every", type=int, default=int(adapt.get("adapt_every", 3)))
    parser.add_argument("--server", action="store_true", help="Run FastAPI/SSE Agent Server for AgentDashboard")
    parser.add_argument("--port", type=int, default=int(server.get("port", 5050)), help="Port for the Agent server")
    return parser


def parse_cli_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse Hyperflow CLI arguments."""
    return build_parser().parse_args(argv)
