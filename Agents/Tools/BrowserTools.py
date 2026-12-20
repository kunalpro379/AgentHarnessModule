"""Browser automation tools powered by vercel-labs/agent-browser CLI & MCP.

Requires `agent-browser` installed globally (`npm install -g agent-browser && agent-browser install`)
or available via `npx -y agent-browser`.
"""
from __future__ import annotations

import shutil
import subprocess
from typing import List

from Agents.Tools.tool import tool


def _run_browser(args: List[str], session: str = "default", timeout: int = 30) -> str:
    exe = shutil.which("agent-browser")
    cmd = [exe, "--session", session, *args] if exe else ["npx", "-y", "agent-browser", "--session", session, *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if proc.returncode != 0:
            return f"error (exit {proc.returncode}): {err or out}"
        return out or "ok"
    except Exception as exc:
        return f"error running agent-browser: {exc}"


@tool(description="Open a URL in the agent-browser session.")
def browser_open(url: str, session: str = "default") -> str:
    return _run_browser(["open", url], session=session)


@tool(description="Take an interactive accessibility-tree snapshot with @eN element refs.")
def browser_snapshot(session: str = "default", interactive_only: bool = True) -> str:
    args = ["snapshot", "-i"] if interactive_only else ["snapshot"]
    return _run_browser(args, session=session)


@tool(description="Click an element ref (e.g. '@e1') or selector from the latest snapshot.")
def browser_click(target: str, session: str = "default") -> str:
    return _run_browser(["click", target], session=session)


@tool(description="Fill an input element ref (e.g. '@e2') with text.")
def browser_fill(target: str, value: str, session: str = "default") -> str:
    return _run_browser(["fill", target, value], session=session)


@tool(description="Get text, title, or current URL from the browser ('url', 'title', or 'text <ref>').")
def browser_get(what: str = "url", target: str = "", session: str = "default") -> str:
    args = ["get", what] + ([target] if target else [])
    return _run_browser(args, session=session)


@tool(description="Capture a screenshot to a file path.")
def browser_screenshot(path: str = "screenshot.png", session: str = "default") -> str:
    return _run_browser(["screenshot", path], session=session)


@tool(description="Close the agent-browser session.")
def browser_close(session: str = "default") -> str:
    return _run_browser(["close"], session=session)


BROWSER_TOOLS = [
    browser_open,
    browser_snapshot,
    browser_click,
    browser_fill,
    browser_get,
    browser_screenshot,
    browser_close,
]
