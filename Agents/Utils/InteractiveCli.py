"""Interactive REPL, slash commands, gray reasoning streaming, and autonomous runs."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from Agents.Cli.Console import C_SAFFRON, C_SLATE, Console, Spinner, event_printer
from Agents.Utils.Banner import print_run_result


def _autonomy_prompt(original: str) -> str:
    return (
        f"Original task: {original}\n\n"
        "Continue autonomously toward that goal. Keep working with tools until the "
        "goal is genuinely achieved and verified — do not redo steps you already "
        "completed, and do not start unrelated work. If the goal is already fully "
        "achieved, reply with exactly: DONE"
    )


def _is_finished(result) -> bool:
    return (result.text or "").strip().upper().startswith("DONE")


def _confirm_continue(console: Console) -> bool:
    try:
        ans = input(console.paint(C_SAFFRON, "agent paused — continue? [y/N] ")).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return ans in ("y", "yes")


def run_one(
    task_text: str,
    *,
    harness,
    console: Console,
    model,
    provider: str,
    log_path: str,
    show_task: bool = True,
    finance_runtime=None,
    partner=None,
    conv_state: dict | None = None,
):
    """Run a single task with clean divider layout, gray reasoning stream, and markdown output."""
    if show_task:
        prompt_mark = console.paint(C_SAFFRON, "❯") if console.color else ">"
        console.line(f"{prompt_mark} {task_text}")
    console.divider()

    stream_cb = console.cli_stream_printer()
    prev_on_stream = getattr(model, "on_stream", None)
    if hasattr(model, "on_stream"):
        model.on_stream = stream_cb

    display_harness = harness
    try:
        with Spinner("working", frames="dots") as sp:
            if finance_runtime is not None and partner is not None:
                resp = finance_runtime.orchestrator.run_turn(
                    partner=partner,
                    message=task_text,
                    conversation_id=(conv_state or {}).get("id"),
                    model_name=getattr(model, "model", "") or "",
                    model_override=model,
                    on_log=event_printer(console),
                )
                if conv_state is not None and resp.get("conversationId"):
                    conv_state["id"] = resp["conversationId"]
                result = SimpleNamespace(
                    status=resp.get("status", "done"),
                    text=resp.get("reply", ""),
                    steps=int(resp.get("steps", 1)),
                )
                ts = resp.get("tracerSummary") or {
                    "model_latency_s": round(float(resp.get("latencyMs", 0)) / 1000.0, 3),
                    "tool_latency_s": 0.0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "tool_calls": 0,
                    "failures": 0 if resp.get("success", True) else 1,
                    "by_tool": {},
                }
                display_harness = SimpleNamespace(tracer=SimpleNamespace(summary=lambda: ts))
            else:
                result = harness.run(task_text)
            stream_cb.flush()
            sp.done()
    finally:
        if hasattr(model, "on_stream"):
            model.on_stream = prev_on_stream

    print_run_result(
        console,
        result=result,
        harness=display_harness,
        model=model,
        provider=provider,
        log_path=log_path,
    )
    return result


def run_autonomous(
    first_task: str,
    *,
    args,
    harness,
    console: Console,
    model,
    log_path: str,
    show_task: bool = True,
    finance_runtime=None,
    partner=None,
    conv_state: dict | None = None,
) -> int:
    """Execute a task once or loop autonomously until DONE."""
    result = run_one(
        first_task,
        harness=harness,
        console=console,
        model=model,
        provider=args.provider,
        log_path=log_path,
        show_task=show_task,
        finance_runtime=finance_runtime,
        partner=partner,
        conv_state=conv_state,
    )
    while args.autonomous and not _is_finished(result):
        if args.interactive and not _confirm_continue(console):
            console.dim("  autonomous loop stopped by user")
            break
        try:
            result = run_one(
                _autonomy_prompt(first_task),
                harness=harness,
                console=console,
                model=model,
                provider=args.provider,
                log_path=log_path,
                show_task=False,
                finance_runtime=finance_runtime,
                partner=partner,
                conv_state=conv_state,
            )
        except KeyboardInterrupt:
            console.warn("  interrupted — returning to prompt")
            break
    return 0 if result.status == "done" else 1


def _handle_permissions_cmd(workspace: Path, console: Console) -> None:
    from Agents.HITL.Policy import PermissionStore
    from Agents.Paths import state_dir

    store = PermissionStore(state_dir(workspace.resolve()) / "permissions.json")
    console.divider()
    if not store.tools and not store.groups:
        console.dim("  no saved grants")
    for tool in store.tools:
        console.line(f"  {console.paint(C_SAFFRON, 'tool ')}{tool}")
    for group in store.groups:
        console.line(f"  {console.paint(C_SAFFRON, 'group')} {group}*")
    try:
        ans = input(console.paint(C_SAFFRON, "  clear all grants? [y/N] ")).strip().lower()
    except (EOFError, KeyboardInterrupt):
        ans = ""
    if ans in ("y", "yes"):
        store.clear()
        console.ok("permissions cleared")
    console.divider()


def run_repl(
    *,
    args,
    harness,
    console: Console,
    model,
    log_path: str,
    on_task_done=None,
    finance_runtime=None,
    partner=None,
) -> int:
    """Interactive prompt loop supporting slash commands and optional Harness² hook."""
    exit_code = 0
    conv_state: dict = {"id": None}
    workspace = Path(args.workspace).resolve()
    while True:
        try:
            prompt_str = console.paint(C_SAFFRON, "❯ ") if console.color else "> "
            task = input(prompt_str).strip()
        except (EOFError, KeyboardInterrupt):
            console.line()
            break
        if not task:
            continue
        if task.lower() in ("exit", "quit", "/exit", "/quit"):
            break
        if task.lower() in ("/perms", "/permissions"):
            _handle_permissions_cmd(workspace, console)
            continue
        try:
            code = run_autonomous(
                task,
                args=args,
                harness=harness,
                console=console,
                model=model,
                log_path=log_path,
                show_task=False,
                finance_runtime=finance_runtime,
                partner=partner,
                conv_state=conv_state,
            )
            exit_code = code if code else exit_code
            if callable(on_task_done):
                on_task_done()
        except KeyboardInterrupt:
            console.warn("  interrupted — agent state kept, type 'exit' to quit")
        except Exception as exc:
            console.line(console.paint(C_SLATE, f"  error: {exc}"))
    console.farewell()
    return exit_code
