from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .Permission import Risk

Approver = Callable[[str, dict, Risk], bool]


def deny_all(name: str, arguments: dict, risk: Risk) -> bool:
    return False


class PermissionStore:
    """Persistent 'always allow' grants, stored as JSON."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.tools: list[str] = []
        self.groups: list[str] = []
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.tools = list(data.get("tools", []))
            self.groups = list(data.get("groups", []))
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(
            {"tools": self.tools, "groups": self.groups}, indent=2),
            encoding="utf-8")

    def allows(self, name: str) -> bool:
        return name in self.tools or any(name.startswith(g) for g in self.groups)

    def grant_tool(self, name: str) -> None:
        if name not in self.tools:
            self.tools.append(name)
            self.save()

    def grant_group(self, prefix: str) -> None:
        if prefix not in self.groups:
            self.groups.append(prefix)
            self.save()

    def clear(self) -> None:
        self.tools, self.groups = [], []
        self.save()


def _clip(text: str, n: int = 90) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"



_BUILTIN_ACTIONS = {
    "read_file": "Read a file",
    "write_file": "Write a file",
    "edit_file": "Edit a file",
    "apply_patch": "Apply a patch to files",
    "list_dir": "List a directory",
    "find_files": "Search for files",
    "search": "Search file contents",
    "find_symbol": "Find a code symbol",
    "repo_map": "Map the repository",
    "run_tests": "Run the test suite",
    "run_linter": "Run the linter",
    "run_typecheck": "Run the type checker",
    "build": "Build the project",
    "run_command": "Run a shell command",
    "shell": "Run a shell command",
    "update_plan": "Update the task plan",
    "delegate": "Delegate work to a sub-agent",
    "remember": "Save a fact to memory",
    "recall": "Search memory",
    "forget": "Delete a memory",
    "past_runs": "Look up past runs",
    "load_skill": "Load a skill's instructions",
}


def _mcp_meta(name: str):
    try:
        from Agents.MCP.Meta import meta_for_tool
        return meta_for_tool(name)
    except Exception:
        return None


def _tool_verb(meta: dict, tool: str) -> str:
    prefix = str(meta.get("tool_prefix") or "")
    if prefix and tool.startswith(prefix):
        return tool[len(prefix):]
    return tool


def _tool_command(name: str) -> str:
    """Return the raw MCP tool name for qualified names, else the name."""
    meta = _mcp_meta(name)
    if meta and meta.get("tool"):
        return str(meta["tool"])
    if name.startswith("mcp_"):
        parts = name.split("_", 2)
        return parts[2] if len(parts) > 2 else name
    return name


def _humanize(name: str, arguments: dict) -> tuple[str, list[str]]:
    """Return (human title, detail lines) for an approval prompt."""
    meta = _mcp_meta(name)
    details: list[str] = []

    if meta:
        tool = str(meta.get("tool") or _tool_command(name))
        verb = _tool_verb(meta, tool)
        labels = meta.get("action_labels") or {}
        label = str(meta.get("label") or "MCP")
        title = (labels.get(tool) or labels.get(verb)
                 or f"{label}: {verb}")

        if str(meta.get("kind") or "").lower() == "browser":
            if verb == "open" and arguments.get("url"):
                details.append(f"page: {_clip(arguments['url'], 110)}")
            elif verb in ("click", "fill", "type", "select", "check",
                          "uncheck", "hover", "focus", "get_text") \
                    and arguments.get("selector"):
                details.append(f"element: {_clip(arguments['selector'], 80)}")
                if arguments.get("text"):
                    details.append(f"text: {_clip(arguments['text'], 80)}")
            elif verb == "eval":
                script = str(arguments.get("script", ""))
                line = ""
                for raw in script.splitlines():
                    s = raw.strip()
                    if not s or s in ("(() => {", "{", "}", "})()",
                                      ")();", "})()"):
                        continue
                    line = s
                    break
                details.append(f"script: {_clip(line or script, 110)}")
            elif verb == "press" and arguments.get("key"):
                details.append(f"key: {arguments['key']}")
            elif verb in ("wait_for_selector",) and arguments.get("selector"):
                details.append(f"waiting for: {_clip(arguments['selector'], 80)}")
            elif verb == "screenshot" and arguments.get("path"):
                details.append(f"saves to: {arguments['path']}")
            if arguments.get("session"):
                details.append(f"session: {arguments['session']}")
        else:
            for key in ("url", "path", "file_path", "output_path", "range",
                        "sheet_name", "selector", "text", "command"):
                if arguments.get(key):
                    details.append(f"{key}: {_clip(arguments[key], 80)}")
                    break
        return title, details

    title = _BUILTIN_ACTIONS.get(name, name.replace("_", " "))
    for key in ("path", "file", "command", "cmd", "url", "query", "pattern"):
        if arguments.get(key):
            label = "file" if key == "path" and name in (
                "write_file", "edit_file", "apply_patch") else key
            details.append(f"{label}: {_clip(arguments[key], 100)}")
            break
    if name in ("run_command", "shell", "run_tests", "run_linter",
                "run_typecheck", "build") and arguments.get("command"):
        details = [f"command: {_clip(arguments['command'], 110)}"]
    return title, details


def _group_prefix(name: str) -> str | None:
    meta = _mcp_meta(name)
    if meta and meta.get("server"):
        return f"mcp_{meta['server']}_"
    return None


def _risk_label(risk: Risk) -> str:
    return {Risk.READ: "read-only", Risk.WORKSPACE_WRITE: "workspace change",
            Risk.EXTERNAL: "external/network", Risk.DANGEROUS: "sensitive"}.get(
                risk, risk.name)


def make_console_approver(store: PermissionStore | None = None) -> Approver:
    def approver(name: str, arguments: dict, risk: Risk) -> bool:
        if store is not None and store.allows(name):
            return True
        from Agents.Cli.Console import pause_spinners, resume_spinners
        pause_spinners()
        try:
            sys.stdout.write("\r\x1b[2K")
            sys.stdout.flush()
            title, details = _humanize(name, arguments or {})
            print()
            print(f"  ⚠  {title}   [{_risk_label(risk).upper()}]")
            for line in details:
                print(f"     {line}")
            print(f"     tool: {name}")
            group = _group_prefix(name)
            choices = "[y] allow once   [a] always this tool   [n] deny"
            if group:
                choices += "   [g] always this whole group"
            print(f"     {choices}")
            try:
                answer = input("     ▸ ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                return False
            if answer in ("y", "yes"):
                return True
            if answer in ("a", "always") and store is not None:
                store.grant_tool(name)
                print(f"     ✓ will always allow {name}")
                return True
            if answer in ("g", "group") and store is not None and group:
                store.grant_group(group)
                print(f"     ✓ will always allow {group}*")
                return True
            return False
        finally:
            resume_spinners()

    return approver


def console_approver(name: str, arguments: dict, risk: Risk) -> bool:
    return make_console_approver()(name, arguments, risk)


@dataclass
class Decision:
    allowed: bool
    risk: Risk
    reason: str
    asked: bool = False


class PermissionPolicy:
    def __init__(self, auto_approve: Risk = Risk.WORKSPACE_WRITE,
                 approver: Approver = deny_all,
                 deny_above: Risk = Risk.DANGEROUS,
                 policies: list | None = None):
        self.auto_approve = auto_approve
        self.approver = approver
        self.deny_above = deny_above
        self.policies = list(policies or [])

    def check(self, name: str, arguments: dict, risk: Risk) -> Decision:
        if risk > self.deny_above:
            return Decision(False, risk, f"{risk.name} actions are disabled by policy", asked=False)
        for policy in self.policies:
            verdict = policy.evaluate(name, arguments or {}, risk)
            if verdict is False:
                return Decision(False, risk, "denied by authorization policy", asked=False)
            if verdict is True:
                return Decision(True, risk, "permitted by authorization policy", asked=False)
        if risk <= self.auto_approve:
            return Decision(True, risk, f"auto-approved ({risk.name} <= {self.auto_approve.name})", asked=False)
        allowed = bool(self.approver(name, arguments, risk))
        reason = "approved by user" if allowed else "denied by user"
        return Decision(allowed, risk, reason, asked=True)
