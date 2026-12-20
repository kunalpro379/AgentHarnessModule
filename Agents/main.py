"""Hyperflow HarnessAgents entrypoint wiring CLI args, UI helpers, HarnessBuilder, and Webserver."""
from __future__ import annotations

import sys
from pathlib import Path

_HARNESS_ROOT = Path(__file__).resolve().parent.parent
if str(_HARNESS_ROOT) not in sys.path:
    sys.path.insert(0, str(_HARNESS_ROOT))

from Agents.Agents.AgentConfig import AgentConfig
from Agents.Paths import agents_dir
from Agents.Cli.Console import Console, Spinner, event_printer
from Agents.HarnessBuilder import build_harness
from Agents.Paths import state_dir
from Agents.Tools.Toolset import coding_tools
from Agents.Utils import (
    attach_mcp_tools,
    build_cli_model,
    discover_plugins,
    parse_cli_args,
    print_finance_startup_status,
    print_harness_ready,
    run_adaptation,
    run_autonomous,
    run_repl,
    splash,
    start_auto_square,
)


def _launch_server(args) -> int:
    try:
        from Webserver import server

        return server.run_server(port=args.port, host="0.0.0.0", args=args) or 0
    except Exception as exc:
        Console().warn(f"Failed to launch Harness server: {exc}")
        return 1


def main(argv=None) -> int:
    args = parse_cli_args(argv)
    if args.server:
        return _launch_server(args)

    console = Console()
    splash(console)

    workspace = Path(args.workspace).resolve()
    if args.workspace == "." and not agents_dir(workspace).is_dir() and agents_dir(_HARNESS_ROOT).is_dir():
        workspace = _HARNESS_ROOT

    model_error = None
    model = None
    label = str(args.provider)
    with Spinner("loading model", frames="dots", min_time=0.2) as sp:
        try:
            model = build_cli_model(args)
            if hasattr(model, "warmup"):
                model.warmup()
            label = getattr(model, "name", args.provider)
            if getattr(model, "model", None):
                label += f"/{model.model}"
            sp.done(console.paint("bold_green", "✓") + f" model: {label}")
        except Exception as exc:
            model_error = exc
            sp.done(console.paint("yellow", "!") + f" model: {exc}")

    if args.benchmark:
        if model_error is not None:
            console.warn(f"Cannot run benchmark without a configured model: {model_error}")
            return 1
        return run_adaptation(args, model, console)

    interactive_repl = not args.task
    if interactive_repl and model_error is None:
        console.dim("  no task given — interactive mode (type 'exit' to quit)")

    profile = getattr(args, "profile", "finance")
    finance_runtime = None
    partner = None
    log_path = args.log or str(state_dir(workspace) / "events.jsonl")

    if profile == "finance":
        from Usecases.Finance.FinanceBuilder import FinanceBuilder

        with Spinner("loading memory, context & RAG", frames="dots", min_time=0.2) as sp:
            finance_runtime = FinanceBuilder(workspace, ingest_on_init=False)
            warm = finance_runtime.warm_start_parallel(qa_limit=8)
            partner = finance_runtime.authenticator.resolve(partner_id=args.partner)
            sp.done(
                console.paint("bold_green", "✓")
                + f" memory + context + RAG + eval ready ({warm.get('elapsed_ms', 0)}ms)"
            )

        print_finance_startup_status(console, warm, partner_code=partner.partner_code)
        if model_error is not None:
            console.warn(
                "Set NVIDIA_API_KEY in HarnessAgents/.env (or pass --api-key / --provider scripted) to chat with the agent."
            )
            return 1
        plugins = []
        mcp_total = 0
        config = AgentConfig(
            max_steps=args.max_steps,
            context_budget=args.budget,
            sandbox=args.sandbox,
            sandbox_image=args.image,
            preset=args.preset,
            interactive=args.interactive,
            auto_approve=args.auto_approve,
            memory=False,
            checkpoint_on_start=False,
            background_tasks=args.background,
            allow_delegate=True,
            multi_agent=True,
            tool_policy="partner_safe",
            profile="finance",
        )
        with Spinner("starting finance harness", frames="dots", min_time=0.2) as sp:
            harness, log = finance_runtime.build_harness_for_partner(
                partner=partner,
                model=model,
                config=config,
                log_path=log_path,
            )
            tools = harness.tools
            extras = ["partner-memory", "chroma-rag", "multi-agent"]
            sp.done()
    else:
        if model_error is not None:
            console.warn(f"Model setup failed: {model_error}")
            return 1
        config = AgentConfig(
            max_steps=args.max_steps,
            context_budget=args.budget,
            sandbox=args.sandbox,
            sandbox_image=args.image,
            preset=args.preset,
            interactive=args.interactive,
            auto_approve=args.auto_approve,
            memory=args.memory,
            memory_path=args.memory_path,
            background_tasks=args.background,
        )
        with Spinner("registering tools", frames="dots", min_time=0.2) as sp:
            tools = coding_tools(args.preset)
            sp.done(console.paint("bold_green", "✓") + f" {len(tools.names)} built-in tool(s)")

        plugins = discover_plugins(workspace, console=console)
        mcp_total = attach_mcp_tools(
            workspace, tools, mcp_config=args.mcp_config, no_mcp=args.no_mcp, console=console
        )

        with Spinner("starting harness", frames="dots", min_time=0.2) as sp:
            harness, log = build_harness(
                workspace=workspace,
                model=model,
                config=config,
                tools=tools,
                plugins=plugins,
                log_path=log_path,
                use_cache=False,
                profile=profile,
            )
            extras = ["agent-memory"] if getattr(harness, "memory_bridge", None) else []
            sp.done()

    print_harness_ready(
        console,
        label=label,
        workspace=str(workspace.name),
        builtin_tools=len(tools.names),
        mcp_tools=mcp_total,
        plugin_count=len(getattr(plugins, "_plugins", plugins)) if plugins else 0,
        extras=extras,
    )
    log.subscribe(event_printer(console))

    if not interactive_repl:
        return run_autonomous(
            args.task,
            args=args,
            harness=harness,
            console=console,
            model=model,
            log_path=log_path,
            finance_runtime=finance_runtime,
            partner=partner,
        )

    on_done = None if profile == "finance" else start_auto_square(args, model, console, tools, plugins)
    return run_repl(
        args=args,
        harness=harness,
        console=console,
        model=model,
        log_path=log_path,
        on_task_done=on_done,
        finance_runtime=finance_runtime,
        partner=partner,
    )


if __name__ == "__main__":
    raise SystemExit(main())
