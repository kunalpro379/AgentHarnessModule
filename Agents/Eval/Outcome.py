from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from Agents.Agents.AgentResult import AgentResult


@dataclass
class Outcome:
    status: str
    tests_ran: bool = False
    tests_passed: bool = False
    files_changed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def evaluate(result: AgentResult, workspace: str | Path,
             test_command: str | None = None) -> Outcome:
    ws = Path(workspace)
    out = Outcome(status=result.status)
    try:
        diff = subprocess.run(["git", "status", "--short"], cwd=ws,
                              capture_output=True, text=True, errors="replace", timeout=10)
        out.files_changed = [l[3:] for l in diff.stdout.splitlines() if l.strip()]
    except Exception:
        pass
    cmd = test_command or f'"{__import__("sys").executable}" -m pytest -q'
    try:
        res = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, errors="replace",
                             timeout=300, shell=True)
        out.tests_ran = True
        out.tests_passed = res.returncode == 0
        if res.returncode == 5:
            out.notes.append("no tests collected")
    except Exception as e:
        out.notes.append(f"test run failed: {e}")
    if result.status == "done" and out.tests_ran and not out.tests_passed:
        out.notes.append("agent reported done but tests still fail")
    return out
