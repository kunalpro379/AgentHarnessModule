"""Harness² CLI sweep and background session adaptation helpers."""
from __future__ import annotations

import threading
from pathlib import Path

from Agents.Cli.Console import C_SAFFRON, Console, Spinner
from Agents.Utils.ResourceLoader import attach_mcp_tools, discover_plugins


def build_square_benchmark(args, name: str, workspace: Path, model):
    """Instantiate either the session benchmark or a named benchmark dataset."""
    from Agents.Benchmarks.BenchmarkFactory import BenchmarkFactory
    from Agents.Benchmarks.SessionBenchmarkAdapter import SessionBenchmarkAdapter

    if name == "session":
        from Agents.Paths import state_dir

        return SessionBenchmarkAdapter(
            state_dir(workspace) / "learnings" / "runs.jsonl",
            workspace,
            model,
            judge_model=model,
        )
    return BenchmarkFactory.create(
        name,
        Path(args.dataset_root),
        workspace,
        model,
        judge_model=model,
    )


def square_engine(args, solver_model, console: Console, benchmark, tools, plugins):
    """Construct an AdaptationEngine configured from CLI sweep flags."""
    from Agents.Adaptation.AdaptationEngine import AdaptationEngine
    from Agents.Adaptation.Config.SweepConfig import SweepConfig
    from Agents.Agents.AgentConfig import AgentConfig

    agent_config = AgentConfig(
        max_steps=args.max_steps,
        context_budget=args.budget,
        preset=args.preset,
        interactive=False,
        memory=False,
    )
    config = SweepConfig(
        benchmark,
        Path(args.workspace).resolve(),
        Path(args.square_output),
        k=args.square_k,
        mode=args.square_mode,
        seed=args.square_seed,
        agent_config=agent_config,
    )
    return AdaptationEngine(
        config,
        solver_model,
        solver_model,
        tools=tools,
        plugins=plugins,
        console=console,
    )


def print_square_rows(console: Console, rows) -> int:
    """Print Harness² sweep summary rows and return CLI exit code."""
    for row in rows:
        score = "ungraded" if row.score is None else f"{row.score:.2%}"
        console.line(
            f"{row.domain}/{row.task_id}: {row.status}, chosen={row.chosen_label}, score={score}"
        )
    return 0 if all(row.status == "ok" for row in rows) else 1


def run_adaptation(args, solver_model, console: Console, tools=None, plugins=None) -> int:
    """Execute a full CLI benchmark Harness² adaptation sweep."""
    from Agents.Tools.Toolset import coding_tools

    workspace = Path(args.workspace).resolve()
    benchmark = build_square_benchmark(args, args.benchmark, workspace, solver_model)
    if tools is None:
        with Spinner("registering tools", frames="scan", min_time=0.3) as sp:
            tools = coding_tools(args.preset)
            sp.done(console.paint("bold_green", "✓") + f" {len(tools.names)} built-in tool(s)")
        attach_mcp_tools(workspace, tools, mcp_config=args.mcp_config, no_mcp=args.no_mcp, console=console)
    if plugins is None:
        plugins = discover_plugins(workspace, console=console)
    engine = square_engine(args, solver_model, console, benchmark, tools, plugins)
    return print_square_rows(console, engine.run(args.square_tasks))


def start_auto_square(args, model, console: Console, tools, plugins):
    """Return a trigger function that quietly runs Harness² every --adapt-every tasks."""
    square_lock = threading.Lock()
    square_count = {"n": 0}

    def trigger() -> None:
        if args.adapt_every <= 0:
            return
        square_count["n"] += 1
        if square_count["n"] % args.adapt_every:
            return
        if not square_lock.acquire(blocking=False):
            console.dim("  harness-square: previous sweep still running — skipped")
            return

        def worker() -> None:
            try:
                console.dim("  ◈ harness-square: adapting from recent runs…")
                workspace = Path(args.workspace).resolve()
                benchmark = build_square_benchmark(args, "session", workspace, model)
                engine = square_engine(args, model, console, benchmark, tools, plugins)
                engine.executor.console = None
                engine.executor.verbose = False
                rows = engine.run(2)
                summary = ", ".join(f"{r.task_id}→{r.chosen_label}" for r in rows)
                console.line(
                    "  " + console.paint(C_SAFFRON, "◈") + f" harness-square done: {summary or 'no tasks'}"
                )
            except Exception as exc:
                console.warn(f"  harness-square sweep failed: {exc}")
            finally:
                square_lock.release()

        threading.Thread(target=worker, daemon=True).start()

    return trigger
