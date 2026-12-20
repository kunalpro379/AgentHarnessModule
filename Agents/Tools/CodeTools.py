from __future__ import annotations

import sys
import uuid
from pathlib import Path

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput
from Agents.Tools.ShellTool import format_exec

_DEFAULT_TIMEOUT = 120


def run_python(ctx: ToolContext, code: str, timeout: int = _DEFAULT_TIMEOUT) -> ToolOutput:
    """Execute Python code in the workspace sandbox and return output.

    Each call runs in a fresh process; files written to the workspace persist,
    in-memory state does not.

    Args:
        code: Python source code to execute.
        timeout: Seconds before the process is killed (default 120).
    """
    src = (code or "").strip()
    if not src:
        raise ToolError("code must not be empty")
    if ctx.sandbox is None:
        raise ToolError("no sandbox configured for code execution")
    tmp_dir = Path(ctx.workspace) / ".agent_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    script = tmp_dir / f"repl_{uuid.uuid4().hex[:10]}.py"
    script.write_text(src, encoding="utf-8")
    try:
        rel = script.relative_to(Path(ctx.workspace))
        sandbox_name = getattr(ctx.sandbox, "name", "")
        if sandbox_name == "docker":
            exe = "python3"
        else:
            exe = sys.executable if " " not in sys.executable else "python"
        res = ctx.sandbox.run(f"{exe} {rel}", timeout=timeout, cwd=".")
    finally:
        try:
            script.unlink(missing_ok=True)
        except OSError:
            pass
    return ToolOutput(format_exec(res, ctx.workspace), is_error=not res.ok,
                      kind="shell",
                      data={"exit_code": res.exit_code, "timed_out": res.timed_out})


def register_code_tools(registry) -> None:
    registry.register(run_python, name="run_python", risk=Risk.WORKSPACE_WRITE)
