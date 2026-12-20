"""First-class `agent_browser` tool wrapping the installed Vercel `agent-browser` CLI.

Gives every agent direct browser automation (`open`, `snapshot`, `click`, `fill`,
`type`, `press`, `scroll`, `get`, `screenshot`, `close`, etc.) without waiting on
an external MCP server handshake.
"""
from __future__ import annotations

import shutil
import subprocess
from typing import Any

from Agents.Tools.BaseTool import ToolOutput


def _find_cli() -> str | None:
    return (
        shutil.which("agent-browser")
        or shutil.which("agent-browser.cmd")
        or shutil.which("agent-browser.ps1")
    )


def register_agent_browser_tool(harness: Any) -> bool:
    """Register `agent_browser` onto `harness` when the CLI is available."""
    from Agents.HITL.Permission import Risk

    cli = _find_cli()
    if not cli:
        return False

    def agent_browser(command: str, timeout_s: int = 60) -> ToolOutput:
        """Drive a live Chrome/Chromium browser using the installed `agent-browser` CLI.

        Examples:
          - `open https://www.amazon.in`
          - `snapshot -i`  (returns interactive element refs like @e1, @e2)
          - `fill @e3 "wireless earphones"`
          - `click @e4`
          - `press Enter`
          - `scroll down 600`
          - `get text @e12`
          - `screenshot page.png`
          - `close`

        Always use `snapshot -i` after navigating to discover `@eN` element refs before clicking or filling.
        For logins, OTPs, payments, or final purchase confirmations, pause and ask the user to complete or confirm that step directly.

        Args:
            command: Subcommand and arguments passed to `agent-browser` (do NOT repeat `agent-browser`).
            timeout_s: Command timeout in seconds (default 60).
        """
        raw = (command or "").strip()
        if not raw:
            return ToolOutput("command is required (e.g. 'open https://example.com' or 'snapshot -i').", is_error=True)
        # Guard against accidentally prefixing `agent-browser`
        if raw.lower().startswith("agent-browser "):
            raw = raw[len("agent-browser "):].strip()

        if cli.lower().endswith(".ps1"):
            full_cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", f"& '{cli}' {raw}"]
        else:
            full_cmd = f'"{cli}" {raw}'

        try:
            proc = subprocess.run(
                full_cmd,
                shell=isinstance(full_cmd, str),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(5, min(int(timeout_s or 60), 180)),
            )
            out = (proc.stdout or "").strip()
            err = (proc.stderr or "").strip()
            combined = "\n".join(p for p in (out, f"[stderr]\n{err}" if err else "") if p).strip()
            if len(combined) > 16000:
                combined = combined[:16000] + "\n... [truncated]"
            if proc.returncode != 0:
                return ToolOutput(combined or f"agent-browser exited with code {proc.returncode}", is_error=True)
            return ToolOutput(combined or "OK")
        except subprocess.TimeoutExpired:
            return ToolOutput(f"agent-browser timed out after {timeout_s}s.", is_error=True)
        except Exception as exc:
            return ToolOutput(f"agent-browser failed: {exc}", is_error=True)

    harness.tools.register(agent_browser, name="agent_browser", risk=Risk.WORKSPACE_WRITE)
    return True
