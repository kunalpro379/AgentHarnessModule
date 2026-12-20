from __future__ import annotations

from Agents.HITL.Permission import Risk, classify_command
from Agents.Sandbox.Process import ExecResult
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput
from Agents.ContextMgmt.Truncation import truncate_output


def format_exec(res: ExecResult, workspace=None, max_lines: int = 120) -> str:
    parts = []
    if res.timed_out:
        parts.append(f"TIMED OUT after {res.duration_s:.1f}s; the process group was killed.")
    elif res.killed_reason:
        parts.append(f"KILLED ({res.killed_reason}) after {res.duration_s:.1f}s.")
    parts.append(f"exit code: {res.exit_code}")
    if res.stdout:
        trunc = truncate_output(res.stdout, max_lines=max_lines)
        parts.append("--- stdout ---\n" + trunc.text)
    if res.stderr:
        trunc = truncate_output(res.stderr, max_lines=max_lines)
        parts.append("--- stderr ---\n" + trunc.text)
    parts.append(f"[{res.duration_s:.2f}s, {res.stdout_bytes} B stdout, {res.stderr_bytes} B stderr]")
    return "\n".join(parts)


def run_command(ctx: ToolContext, command: str, timeout: int = 60, cwd: str = ".") -> ToolOutput:
    """Run a shell command in the workspace sandbox and return exit code, stdout and stderr.

    Args:
        command: The shell command line, for example "python -m pytest -x -q".
        timeout: Seconds before the whole process group is killed.
        cwd: Working directory relative to the workspace root.
    """
    if ctx.sandbox is None:
        raise ToolError("no sandbox configured for shell commands")
    try:
        res = ctx.sandbox.run(command, timeout=timeout, cwd=cwd)
    except ValueError as e:
        raise ToolError(str(e)) from None
    return ToolOutput(format_exec(res, ctx.workspace), is_error=not res.ok,
                      kind="shell",
                      data={"exit_code": res.exit_code, "timed_out": res.timed_out,
                            "duration_s": round(res.duration_s, 3)})


def register_shell_tools(registry) -> None:
    registry.register(run_command, risk=lambda args: classify_command(args.get("command", "")))
